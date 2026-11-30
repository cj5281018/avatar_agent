"""Executed on stdin inside the demo gateway by demo.py."""
import asyncio
import json
import os
import secrets
import sys

from fastapi import HTTPException

from avatar_service.db import Store, password_hash, uid
from avatar_service.hr_bridge import HrBridge
from services.gateway.bindings import EmployeeBindings

store = Store(os.environ["AVATAR2_DATA_DIR"])
bridge = HrBridge()
bridge.start(store, lambda *_: None)
bindings = EmployeeBindings(store, os.environ["AVATAR2_BINDING_KEY"])
for handle, user in json.loads(sys.argv[1]).items():
    salt = secrets.token_hex(16)
    with store.open() as db:
        db.execute("INSERT OR IGNORE INTO users VALUES (?,?,?,?,?,?)",
                   (uid("usr"), handle, handle, "admin" if handle == "admin" else "member",
                    salt, password_hash(secrets.token_urlsafe(32), salt)))
    bindings.assign(user, handle)
    try:
        bindings.credential(user)
    except HTTPException as exc:
        if exc.status_code not in (401, 403):
            raise
        bindings.renew(user)
with store.open() as db:
    paired = db.execute("SELECT 1 FROM hr_pairing WHERE ready=1").fetchone()
if not paired:
    if "DEMO_PAIR_CODE" in os.environ:
        asyncio.run(bridge.pair(os.environ["DEMO_PAIR_CODE"]))
    else:
        print("pair")
