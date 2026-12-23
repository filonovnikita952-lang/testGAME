(() => {
    const errors = {
        drive_setup: 'Адміністратору потрібно підключити Google Drive й перевірити папку типу предмета.',
        drive_expired: 'Доступ до Google Drive сплив. Попросіть адміністратора повторно підключити Диск.',
        drive_failed: 'Google Drive недоступний. Повторіть спробу пізніше.',
        csrf: 'Оновіть сторінку та повторіть спробу.',
        forbidden: 'Редагувати фото може адміністратор або майстер.',
        invalid_image: 'Оберіть інше зображення JPEG, PNG або WebP.',
        no_space: 'Бракує місця в інвентарі.',
        duplicate_id: 'Такий ID шаблону вже існує.',
    };

    class ItemPhotoEditor {
        constructor(root, lobbyId, onSaved) {
            this.root = root;
            this.lobbyId = lobbyId;
            const field = name => root.querySelector(`[data-photo-${name}]`);
            this.file = field('file');
            this.icon = field('icon');
            this.status = field('status');
            this.current = field('current');
            this.crop = field('crop');
            this.canvas = root.querySelector('canvas');
            this.zoom = field('zoom');
            this.x = field('x');
            this.y = field('y');
            this.width = root.form?.querySelector('[data-template-width], [id^="item_w_"]');
            this.height = root.form?.querySelector('[data-template-height], [id^="item_h_"]');
            this.file.onchange = () => {
                const file = this.file.files[0];
                if (file) this.load(URL.createObjectURL(file), true);
            };
            this.current.onclick = () => this.load(`${this.endpoint()}?lobby_id=${lobbyId}&original=1`, false);
            field('discard').onclick = () => this.clear();
            field('center').onclick = () => this.center();
            [this.zoom, this.x, this.y, this.width, this.height].forEach(input => {
                input?.addEventListener('input', () => this.draw());
            });
            this.canvas.onpointerdown = e => {
                this.canvas.setPointerCapture(e.pointerId);
                this.drag = { x: e.clientX, y: e.clientY, left: +this.x.value, top: +this.y.value };
            };
            this.canvas.onpointermove = e => {
                if (!this.canvas.hasPointerCapture(e.pointerId)) return;
                const rect = this.canvas.getBoundingClientRect();
                if (this.extraX) this.x.value = this.drag.left - (e.clientX - this.drag.x) * 200 * this.canvas.width / rect.width / this.extraX;
                if (this.extraY) this.y.value = this.drag.top - (e.clientY - this.drag.y) * 200 * this.canvas.height / rect.height / this.extraY;
                this.draw();
            };
            const save = field('save');
            if (save) save.onclick = async () => {
                const response = await this.send(this.endpoint(), { lobby_id: lobbyId }, save);
                if (response?.ok) await onSaved();
            };
        }

        endpoint() {
            return `/api/master/item_template/${this.id}/image`;
        }

        setItem(item, force = false) {
            this.root.hidden = !item;
            const id = item?.template_id ?? item?.id;
            this.size = item?.size;
            if (!force && this.id === id) {
                if (this.icon.value === this.savedIcon) this.icon.value = item?.show_icon ? '1' : '0';
                this.savedIcon = item?.show_icon ? '1' : '0';
                return;
            }
            this.id = id;
            this.clear();
            this.current.hidden = !id;
            this.savedIcon = this.icon.value = item?.show_icon ? '1' : '0';
        }

        clear() {
            this.image = null;
            this.loading = null;
            this.crop.hidden = true;
            this.file.value = '';
            this.status.textContent = '';
        }

        async load(url, local) {
            const image = new Image();
            this.loading = image;
            this.status.textContent = 'Завантаження…';
            try {
                image.src = url;
                await image.decode();
                if (this.loading !== image) return;
                if (image.naturalWidth * image.naturalHeight > 40000000) throw new Error();
                this.image = image;
                if (!local) this.file.value = '';
                this.crop.hidden = false;
                this.center();
                this.status.textContent = '';
            } catch {
                if (this.loading !== image) return;
                this.clear();
                this.status.textContent = local ? errors.invalid_image : 'Немає доступного фото для кадрування.';
            } finally {
                if (this.loading === image) this.loading = null;
                if (local) URL.revokeObjectURL(url);
            }
        }

        center() {
            this.zoom.value = 1;
            this.x.value = this.y.value = 0;
            this.draw();
        }

        draw() {
            if (!this.image) return;
            const { canvas, image } = this;
            const w = Math.max(1, Number(this.width?.value || this.size?.w || 1));
            const h = Math.max(1, Number(this.height?.value || this.size?.h || 1));
            const limit = Math.min(1024, Math.max(image.naturalWidth, image.naturalHeight));
            canvas.width = Math.max(1, Math.round(limit * w / Math.max(w, h)));
            canvas.height = Math.max(1, Math.round(limit * h / Math.max(w, h)));
            const scale = Math.max(canvas.width / image.naturalWidth, canvas.height / image.naturalHeight) * this.zoom.value;
            this.extraX = image.naturalWidth * scale - canvas.width;
            this.extraY = image.naturalHeight * scale - canvas.height;
            const left = -this.extraX * (100 + Number(this.x.value)) / 200;
            const top = -this.extraY * (100 + Number(this.y.value)) / 200;
            canvas.getContext('2d').drawImage(image, left, top, image.naturalWidth * scale, image.naturalHeight * scale);
        }

        async send(url, data, button) {
            if (this.loading || this.root.disabled) return null;
            const id = this.id;
            const body = data instanceof FormData ? data : new FormData();
            if (body !== data) {
                Object.entries(data).forEach(([key, value]) => body.set(key, Array.isArray(value) ? JSON.stringify(value) : value));
            }
            // An unrelated settings change must not overwrite an icon edited in the details panel.
            if (!data.template_id || this.icon.value !== this.savedIcon) body.set('show_icon', this.icon.value);
            button.disabled = this.root.disabled = true;
            this.status.textContent = 'Збереження…';
            try {
                if (this.image) {
                    this.draw();
                    const blob = await new Promise(resolve => this.canvas.toBlob(resolve, 'image/webp', .93));
                    if (!blob || blob.size > 2 * 1024 * 1024) {
                        this.status.textContent = 'Не вдалося підготувати фото до 2 МБ. Оберіть інше.';
                        return null;
                    }
                    body.set('image', blob, 'item.webp');
                }
                const response = await fetch(url, {
                    method: 'POST', body, headers: { 'X-Item-CSRF': this.root.dataset.csrf },
                });
                if (id !== this.id) return null;
                if (response.ok) {
                    this.clear();
                    this.savedIcon = this.icon.value;
                    this.status.textContent = 'Збережено.';
                } else {
                    const result = await response.clone().json().catch(() => ({}));
                    this.status.textContent = errors[result.error] || 'Не вдалося зберегти зміни.';
                }
                return response;
            } catch {
                this.status.textContent = 'Перевірте з’єднання й оновіть дані перед повторною спробою.';
                return null;
            } finally {
                button.disabled = this.root.disabled = false;
            }
        }
    }
    window.ItemPhotoEditor = ItemPhotoEditor;
})();
