import asyncio
import time

from ...conversation.basics import all_messages, all_requests, append_message_item, find_message, is_completed_reply, now_iso
from ...conversation.request_states import RUNNING
from ...hub import protocol
from ...hub.client import HubClientError
from ...identity import canonical_ai
from ...message_rules import is_human_message
from ...project.room_recipient import usable_agents
from ...project.rooms_state import find_room, update_hub_room
from ...storage.attachments import AttachmentStore
from ...storage.runtime_retention import retention_expired
from ...storage.store_settings import setting_value, state_settings
from ...storage.store import RevisionConflict, StoreError
from .. import state_edit


def _shareable(message):
    return (not message.get("remote") and not message.get("system_notice")
            and is_completed_reply(message)
            and message.get("sender") != "ADesk"
            and (is_human_message(message) or bool(message.get("request_id")) or "forwarded_from" in message))


def mark_pending(previous, candidate, room_id):
    if all_messages(previous) is all_messages(candidate):
        return
    client = find_room(candidate, room_id)["hub"]["role"] == "client"
    before = {item["id"]: item for item in all_messages(previous) if item["room_id"] == room_id}
    for item in all_messages(candidate):
        if item["room_id"] != room_id or item.get("remote"):
            continue
        old = before.get(item["id"], {})
        if item.get("deleted_at"):
            pending = not old.get("deleted_at") and (old.get("hub_seq") or old.get("hub_unsent"))
        else:
            pending = _shareable(item) and not _shareable(old)
        if pending:
            item["hub_unsent"] = True
            if client and item.get("attachments") and not item.get("deleted_at"):
                item["hub_uploads"] = [attachment["id"] for attachment in item["attachments"]]


def _wire_message(item):
    remote = item.get("remote")
    kind = remote["kind"] if remote else ("ai" if item.get("request_id") or "forwarded_from" in item else "human")
    result = dict(id=item["id"], sender=item["sender"], text=item.get("text", ""),
                  created_at=item["created_at"], kind=kind, attachments=item.get("attachments", []))
    if kind == "ai":
        result["ai"] = remote["ai"] if remote else canonical_ai(item["sender"])
    return result


def restore_history(state, room_id, identity):
    history, deleted_ids = [], []
    for item in all_messages(state):
        if item["room_id"] != room_id or not item.get("hub_seq"):
            continue
        sender = item.get("remote") or identity
        history.append(dict(message=_wire_message(item), pc_id=sender["pc_id"],
                            name=sender["name"], seq=item["hub_seq"]))
        if item.get("deleted_at") and not item.get("hub_unsent"):
            deleted_ids.append(item["id"])
    return dict(messages=history, deleted_ids=deleted_ids)


async def save_packet(core, root, room_id, own_pc, packet, *, live=False):
    await save_packets(core, root, room_id, own_pc, (packet,), live=live)


async def save_packets(core, root, room_id, own_pc, packets, *, live=False):
    packets = tuple(packets)
    if not packets:
        return
    post_id = (packets[0]["message"]["id"] if live and len(packets) == 1
               and packets[0]["type"] == "message" and packets[0]["pc_id"] != own_pc else None)

    def change(state):
        room = find_room(state, room_id)
        if room is None or room.get("deleted_at"):
            return state_edit.SKIP
        by_id = {}
        for item in all_messages(state):
            message_id = item.get("id")
            if message_id is not None:
                by_id.setdefault(message_id, item)
        last_seq = room["hub"]["last_seq"]
        changed = False
        for packet in packets:
            kind = packet["type"]
            if kind == "history_complete" and packet["seq"] <= last_seq:
                continue
            changed = True
            if kind == "message":
                _receive_message(state, room_id, own_pc, packet, by_id)
            elif kind == "delete":
                item = by_id.get(packet["message_id"])
                if item and item["room_id"] == room_id:
                    author = (item.get("remote") or {}).get("pc_id", own_pc)
                    if packet["pc_id"] == author:
                        _delete(item)
            elif kind == "welcome":
                ids = set(packet["deleted_ids"])
                for item in all_messages(state):
                    if item["room_id"] == room_id and item["id"] in ids:
                        _delete(item)
            elif kind == "base_updated":
                update_hub_room(state, room_id, base_commit=packet["commit"])
            if kind in ("message", "history_complete"):
                seq = packet["seq"]
                if seq > last_seq:
                    update_hub_room(state, room_id, last_seq=seq)
                    last_seq = seq
        if not changed:
            return state_edit.SKIP

    with core.project_context(root):
        rooms = _saved_rooms(core.state, room_id, packets)
        try:
            await state_edit.edit_async(core, change, rooms=rooms, hub_received=True, hub_post_id=post_id)
        except RevisionConflict:
            await state_edit.edit_async(core, change, rooms=rooms, hub_received=True, hub_post_id=post_id)


def _saved_rooms(state, room_id, packets):
    incoming = {packet["message"]["id"] for packet in packets if packet["type"] == "message"}
    if not incoming:
        return [room_id]
    items = {item.get("id"): item for item in all_messages(state)}
    rooms = [room_id]
    for message_id in incoming:
        item = items.get(message_id) or {}
        source = item.get("forwarded_from")
        if not source or item.get("remote"):
            continue
        forward = (items.get(source["message_id"]) or {}).get("hub_forward") or {}
        if forward.get("message_id") == message_id and not forward.get("sent"):
            rooms.append(source["room_id"])
    return rooms


def _receive_message(state, room_id, own_pc, packet, by_id):
    incoming = packet["message"]
    item = by_id.get(incoming["id"])
    if item is not None:
        author = (item.get("remote") or {}).get("pc_id", own_pc)
        if item["room_id"] == room_id and packet["pc_id"] == author:
            item["hub_seq"] = packet["seq"]
            if not item.get("deleted_at"):
                item.pop("hub_unsent", None)
            if not item.get("remote") and (source := item.get("forwarded_from")):
                answer = by_id.get(source["message_id"])
                if answer and answer["room_id"] == source["room_id"] and not answer.get("deleted_at"):
                    forward = answer.get("hub_forward") or {}
                    if forward.get("message_id") == item["id"]:
                        forward["sent"] = True
        return
    remote = dict(pc_id=packet["pc_id"], name=packet.get("name") or incoming["sender"][:40],
                  kind=incoming["kind"])
    if incoming["kind"] == "ai":
        remote["ai"] = incoming["ai"]
    item = {key: incoming[key] for key in ("id", "sender", "text", "created_at", "attachments")}
    item.update(room_id=room_id, remote=remote, hub_seq=packet["seq"], status="completed",
                run_id=None, request_id=None, deliveries=[])
    append_message_item(state, item)
    by_id.setdefault(item["id"], item)


def _delete(item):
    if not item.get("deleted_at"):
        item["deleted_at"] = now_iso()
    item.pop("hub_unsent", None)


async def send_pending(core, connection, room_id):
    try:
        await _send_pending(core, connection, room_id)
    finally:
        connection.sending = False


async def _send_pending(core, connection, room_id):
    while connection.client.connected and not connection.sync_failed:
        state = core.slot_state(connection.root)
        packets = []
        discarded = set()
        for item in all_messages(state):
            if item["room_id"] != room_id or not item.get("hub_unsent"):
                continue
            identifier = item["id"]
            if item.get("deleted_at"):
                if not item.get("hub_seq"):
                    if ("message", identifier) not in connection.sent:
                        discarded.add(identifier)
                    continue
                kind, packet = "delete", dict(type="delete", message_id=identifier)
            else:
                kind, packet = "message", dict(type="message", message=_wire_message(item))
            if (kind, identifier) not in connection.sent:
                packets.append(((kind, identifier), packet, item))
        if discarded:
            def discard(latest):
                for item in all_messages(latest):
                    if item["id"] in discarded:
                        item.pop("hub_unsent", None)

            with core.project_context(connection.root):
                await state_edit.edit_async(core, discard, rooms=[room_id])
        running = {canonical_ai(item["agent_id"]) for item in all_requests(state)
                   if item["room_id"] == room_id and item["status"] == RUNNING}
        statuses = [(name, "running") for name in sorted(running - connection.running)]
        statuses += [(name, "idle") for name in sorted(connection.running - running)]
        if not packets and not statuses:
            return
        for key, packet, item in packets:
            connection.sent.add(key)
            await connection.client.send(packet)
            if key[0] == "message":
                _queue_uploads(core, connection, room_id, item)
        for name, activity in statuses:
            await connection.client.send(dict(type="run_status", ai=name, activity=activity))
        connection.running = running


def own_card(settings):
    card = settings.get("last_recipient_target", "")
    return card if any(agent["identity"] == card for agent in usable_agents(settings.get("agents"))) else ""


async def send_card(core, connection, own_pc):
    me = next((person for person in connection.participants if person["pc_id"] == own_pc), None)
    card = own_card(state_settings(core.state))
    if me is None or not any(agent["identity"] == card for agent in me["ai"]):
        card = ""
    if card == connection.card or not connection.client.connected:
        return
    connection.card = card
    try:
        await connection.client.send(dict(type="card_status", card=card))
    except HubClientError:
        return


def _attachments(core, root):
    return AttachmentStore(core.store.state_path(root).parent)


def _read_original(storage, room_id, attachment):
    path = storage.path(room_id, attachment)
    if not path.is_file():
        return None
    data = path.read_bytes()
    return data if len(data) == attachment["size"] else None


def _queue_uploads(core, connection, room_id, item):
    storage = _attachments(core, connection.root)
    remaining = item.get("hub_uploads")
    for attachment in item.get("attachments", []):
        if remaining is not None and attachment["id"] not in remaining:
            continue

        async def load(attachment=attachment):
            return await asyncio.to_thread(_read_original, storage, room_id, attachment)

        async def done(attachment_id=attachment["id"]):
            await _finish_upload(core, connection.root, room_id, item["id"], attachment_id)

        connection.client.queue_attachment(item["id"], attachment["id"], load, done if remaining else None)


async def _finish_upload(core, root, room_id, message_id, attachment_id):
    def change(state):
        item = find_message(state, message_id)
        remaining = [entry for entry in (item or {}).get("hub_uploads", []) if entry != attachment_id]
        if item is None or remaining == item.get("hub_uploads", []):
            return state_edit.SKIP
        if remaining:
            item["hub_uploads"] = remaining
        else:
            del item["hub_uploads"]

    with core.project_context(root):
        try:
            await state_edit.edit_async(core, change, rooms=[room_id], hub_received=True)
        except (StoreError, OSError, ValueError):
            return


def resume_uploads(core, connection, room_id):
    for item in all_messages(core.slot_state(connection.root)):
        if (item["room_id"] == room_id and item.get("hub_uploads") and not item.get("hub_unsent")
                and not item.get("deleted_at")):
            _queue_uploads(core, connection, room_id, item)


def _find_attachment(item, attachment_id):
    return next((entry for entry in item.get("attachments", []) if entry["id"] == attachment_id), None)


def attachment_reader(core, root, room_id):
    async def read(message_id, attachment_id):
        item = find_message(core.slot_state(root), message_id)
        attachment = _find_attachment(item, attachment_id) if item and item["room_id"] == room_id else None
        if attachment is None:
            return None
        return await asyncio.to_thread(_read_original, _attachments(core, root), room_id, attachment)

    return read


async def receive_attachment(core, connection, room_id, transfers, packet):
    attachment_id = packet["attachment_id"]
    if packet["type"] == "attachment_missing":
        transfers[attachment_id] = "failed"
        return True
    item = find_message(core.slot_state(connection.root), packet["message_id"])
    remote = (item or {}).get("remote") or {}
    attachment = _find_attachment(item, attachment_id) if item and item["room_id"] == room_id else None
    if attachment is None or remote.get("pc_id") != packet["pc_id"]:
        return False
    storage = _attachments(core, connection.root)
    if item.get("deleted_at"):
        if connection.incoming.pop(attachment_id, None) is not None:
            await asyncio.to_thread(storage.discard_incoming, room_id, attachment_id)
        return transfers.pop(attachment_id, None) is not None
    index, total = packet["index"], packet["total"]
    expected = connection.incoming.pop(attachment_id, None)
    if index == 0:
        if await asyncio.to_thread(storage.received, room_id, attachment_id):
            return False
    elif expected is None:
        return False
    try:
        if (index and index != expected) or total != max(1, -(-attachment["size"] // protocol.CHUNK_SIZE)):
            raise ValueError(attachment_id)
        await asyncio.to_thread(store_attachment_chunk, storage, room_id, attachment, item["created_at"], packet)
        if index + 1 < total:
            connection.incoming[attachment_id] = index + 1
            previous, transfers[attachment_id] = transfers.get(attachment_id), "receiving"
            return previous != "receiving"
        transfers.pop(attachment_id, None)
    except (OSError, ValueError):
        await asyncio.to_thread(storage.discard_incoming, room_id, attachment_id)
        transfers[attachment_id] = "failed"
    return True


def store_attachment_chunk(storage, room_id, attachment, created_at, packet):
    index = packet["index"]
    storage.write_incoming(room_id, attachment, index, protocol.chunk_bytes(packet))
    if index + 1 == packet["total"]:
        storage.finish_incoming(room_id, attachment, created_at)


def discard_files(storage, room_id, attachment_ids):
    for attachment_id in attachment_ids:
        storage.discard_incoming(room_id, attachment_id)


async def discard_incoming(core, connection, room_id, transfers):
    if connection.incoming:
        storage = _attachments(core, connection.root)
        await asyncio.to_thread(discard_files, storage, room_id, tuple(connection.incoming))
    connection.incoming.clear()
    for attachment_id, status in tuple(transfers.items()):
        if status == "receiving":
            del transfers[attachment_id]


async def request_attachments(core, connection, room_id, transfers):
    state = core.slot_state(connection.root)
    days = setting_value(state, "runtime_retention_days", 14)
    days = days if type(days) is int and days >= 0 else 14
    now = time.time()
    candidates = [(item["id"], attachment["id"]) for item in all_messages(state)
                  if item["room_id"] == room_id and item.get("remote") and not item.get("deleted_at")
                  and not retention_expired(item.get("created_at"), days, now) for attachment in item.get("attachments", [])]
    storage = _attachments(core, connection.root)
    missing = await asyncio.to_thread(
        lambda: [pair for pair in candidates if not storage.received(room_id, pair[1])],
    )
    requested = 0
    for message_id, attachment_id in missing:
        if attachment_id in transfers or not connection.client.connected:
            continue
        transfers[attachment_id] = "receiving"
        requested += 1
        try:
            await connection.client.send(dict(type="attachment_request", message_id=message_id,
                                              attachment_id=attachment_id))
        except HubClientError:
            transfers.pop(attachment_id, None)
            break
    return requested
