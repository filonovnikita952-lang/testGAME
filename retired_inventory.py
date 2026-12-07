"""Remove items from the retired base grid, including their owned contents."""


def purge_retired_main_inventory(db, item_model):
    removed = 0
    while True:
        batch = item_model.query.filter_by(container_i='inv_main').limit(200).all()
        if not batch:
            break
        pending = list(batch)
        seen = set()
        while pending:
            instance = pending.pop()
            if instance.id in seen:
                continue
            seen.add(instance.id)
            # A removed bag/belt must not leave inaccessible child items behind.
            children = item_model.query.filter(
                item_model.owner_id == instance.owner_id,
                item_model.container_i.in_((f'bag:{instance.id}', f'fast:{instance.id}')),
            ).all()
            pending.extend(children)
            db.session.delete(instance)
            removed += 1
        db.session.flush()
    if removed:
        db.session.commit()
    return removed
