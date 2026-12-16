#!/usr/bin/env python3
"""Make an invite code for a short invite-only demo. Prints the CODE once (share it with your guests; do NOT commit it) and its SHA-256
(what Terraform gets, as TF_VAR_invite_code_sha256). The deployed stack only ever knows the hash."""
import hashlib
import secrets

code = secrets.token_urlsafe(12)
print("invite code (share privately, shown once):", code)
print("TF_VAR_invite_code_sha256=" + hashlib.sha256(code.encode()).hexdigest())
