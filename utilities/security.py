"""Security helpers: CNIC normalization, masking, hashing, encryption, and file validation."""

import base64
import hashlib
import hmac
import os
import re
from pathlib import Path
from typing import Tuple

from flask import current_app
from PIL import Image
from werkzeug.utils import secure_filename


CNIC_DIGITS_RE = re.compile(r"\D+")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{10,16}$")


def normalize_cnic(raw_cnic: str) -> str:
    """Return 13-digit normalized CNIC/B-Form string."""
    return CNIC_DIGITS_RE.sub("", (raw_cnic or "").strip())


def format_cnic(digits: str) -> str:
    """Format 13 digits as XXXXX-XXXXXXX-X."""
    d = normalize_cnic(digits)
    if len(d) == 13:
        return f"{d[:5]}-{d[5:12]}-{d[12]}"
    return digits


def mask_cnic(raw_cnic: str) -> str:
    """Mask CNIC so complete numbers are never exposed publicly (e.g. 35202-*****67-1)."""
    d = normalize_cnic(raw_cnic)
    if len(d) == 13:
        return f"{d[:5]}-*****{d[10:12]}-{d[12]}"
    if len(d) >= 4:
        return f"{'*' * (len(d) - 4)}{d[-4:]}"
    return "****"


def is_valid_cnic(raw_cnic: str) -> bool:
    """Check whether CNIC/B-Form contains exactly 13 digits."""
    return len(normalize_cnic(raw_cnic)) == 13


def is_valid_phone(raw_phone: str) -> bool:
    """Validate phone contact format."""
    cleaned = (raw_phone or "").strip()
    digits = re.sub(r"\D+", "", cleaned)
    return bool(PHONE_RE.match(cleaned)) and 10 <= len(digits) <= 15


def _get_secret_bytes() -> bytes:
    secret = current_app.config.get("SECRET_KEY") or os.environ.get("SECRET_KEY") or "ride-easy-fallback"
    return secret.encode("utf-8")


def hash_cnic(raw_cnic: str) -> str:
    """Deterministic keyed HMAC-SHA256 hash of normalized CNIC for duplicate & login lookup."""
    d = normalize_cnic(raw_cnic)
    key = hashlib.sha256(b"cnic-hash:" + _get_secret_bytes()).digest()
    return hmac.new(key, d.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_cnic_hash(raw_cnic: str, expected_hash: str) -> bool:
    """Constant-time CNIC hash verification."""
    candidate = hash_cnic(raw_cnic)
    return hmac.compare_digest(candidate, expected_hash or "")


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_sensitive(plaintext: str) -> str:
    """Authenticated symmetric encryption for sensitive fields (e.g., CNIC) at rest."""
    data = (plaintext or "").encode("utf-8")
    enc_key = hashlib.sha256(b"cnic-enc:" + _get_secret_bytes()).digest()
    mac_key = hashlib.sha256(b"cnic-mac:" + _get_secret_bytes()).digest()
    nonce = os.urandom(16)
    ks = _keystream(enc_key, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, ks))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + tag + cipher).decode("ascii")


def decrypt_sensitive(token: str) -> str:
    """Decrypt authenticated sensitive token; returns masked placeholder if invalid."""
    if not token:
        return ""
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii"))
        if len(raw) < 48:
            return "[Protected]"
        nonce, tag, cipher = raw[:16], raw[16:48], raw[48:]
        enc_key = hashlib.sha256(b"cnic-enc:" + _get_secret_bytes()).digest()
        mac_key = hashlib.sha256(b"cnic-mac:" + _get_secret_bytes()).digest()
        expected_tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, expected_tag):
            return "[Protected]"
        ks = _keystream(enc_key, nonce, len(cipher))
        plain = bytes(a ^ b for a, b in zip(cipher, ks))
        return plain.decode("utf-8")
    except Exception:
        return "[Protected]"


def allowed_receipt_file(filename: str) -> bool:
    """Check receipt upload file extension."""
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in current_app.config["ALLOWED_RECEIPT_EXTENSIONS"]


def validate_and_save_receipt(file_storage, prefix: str = "rcp") -> Tuple[bool, str]:
    """Validate uploaded receipt (image/PDF) and save safely outside static/."""
    if not file_storage or not file_storage.filename:
        return False, "Please select a receipt file to upload."
    filename = secure_filename(file_storage.filename)
    if not allowed_receipt_file(filename):
        return False, "Invalid file type. Allowed formats: PNG, JPG, JPEG, WEBP, PDF."

    ext = filename.rsplit(".", 1)[1].lower()
    raw_bytes = file_storage.read()
    if not raw_bytes:
        return False, "Uploaded file is empty."
    if len(raw_bytes) > current_app.config["MAX_CONTENT_LENGTH"]:
        return False, "Receipt file exceeds maximum allowed size of 5 MB."

    if ext == "pdf":
        if not raw_bytes.startswith(b"%PDF-"):
            return False, "Uploaded file is not a valid PDF document."
    else:
        from io import BytesIO
        try:
            with Image.open(BytesIO(raw_bytes)) as img:
                img.verify()
        except Exception:
            return False, "Uploaded file is not a valid image."

    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    unique_name = f"{prefix}_{os.urandom(8).hex()}.{ext}"
    dest = upload_dir / unique_name
    dest.write_bytes(raw_bytes)
    return True, unique_name
