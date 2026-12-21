"""Backend SQLite (extrait du script original)."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("demo_gestion_entreprise.db")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS services (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY,
    nom TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL CHECK (role IN ('admin', 'agent')),
    service_id TEXT REFERENCES services(id) ON DELETE SET NULL,
    active INTEGER NOT NULL DEFAULT 0,
    deleted_at TEXT,
    force_logout_at TEXT,
    last_seen_at TEXT,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    revoked_at TEXT
);

CREATE TABLE IF NOT EXISTS device_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    token TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL CHECK (platform IN ('android', 'ios', 'web')),
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recettes (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    service_id TEXT REFERENCES services(id) ON DELETE SET NULL,
    date_recette TEXT NOT NULL,
    libelle TEXT NOT NULL,
    montant REAL NOT NULL CHECK (montant >= 0),
    statut TEXT NOT NULL DEFAULT 'Encaissée' CHECK (statut IN ('Encaissée', 'En attente', 'Annulée')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS materiels (
    id TEXT PRIMARY KEY,
    ref TEXT NOT NULL UNIQUE,
    nom TEXT NOT NULL,
    service_id TEXT REFERENCES services(id) ON DELETE SET NULL,
    qte INTEGER NOT NULL DEFAULT 0 CHECK (qte >= 0),
    seuil INTEGER NOT NULL DEFAULT 0 CHECK (seuil >= 0),
    etat TEXT NOT NULL DEFAULT 'Bon état'
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    titre TEXT NOT NULL,
    corps TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK (target_type IN ('ALL', 'SERVICE')),
    service_id TEXT REFERENCES services(id) ON DELETE SET NULL,
    sender_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
    sender_name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_reads (
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    read_at TEXT NOT NULL,
    PRIMARY KEY (message_id, user_id)
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
    actor_name TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def make_salt() -> str:
    return secrets.token_hex(16)


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()


def verify_password(password: str, salt: str, expected_hash: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), expected_hash)


class GestionEntrepriseDemo:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA_SQL)
        self._seed()

    def _seed(self) -> None:
        for sid, nom, desc in [
            ("srv-caisse", "Caisse & Ventes", "Encaissement quotidien"),
            ("srv-log", "Logistique & Matériel", "Outils et stocks"),
            ("srv-terrain", "Terrain & Opérations", "Interventions extérieures"),
        ]:
            self.conn.execute(
                "INSERT OR IGNORE INTO services (id, nom, description) VALUES (?, ?, ?)",
                (sid, nom, desc),
            )

        if not self.conn.execute("SELECT id FROM profiles WHERE email = ?", ("admin@entreprise.local",)).fetchone():
            salt = make_salt()
            self.conn.execute(
                """
                INSERT INTO profiles (id, nom, email, role, service_id, active, salt, password_hash, created_at)
                VALUES (?, ?, ?, 'admin', 'srv-caisse', 1, ?, ?, ?)
                """,
                (
                    "admin-1",
                    "Administrateur Principal",
                    "admin@entreprise.local",
                    salt,
                    hash_password("admin123", salt),
                    utc_now(),
                ),
            )

        for mid, ref, nom, sid, qte, seuil, etat in [
            ("mat-1", "OUT-01", "Perceuse sans fil 18V", "srv-log", 6, 3, "Bon état"),
            ("mat-2", "OUT-02", "Caisse à outils complète", "srv-log", 2, 3, "Stock bas"),
            ("mat-3", "CAI-01", "Terminal TPE", "srv-caisse", 4, 2, "Bon état"),
        ]:
            self.conn.execute(
                "INSERT OR IGNORE INTO materiels (id, ref, nom, service_id, qte, seuil, etat) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (mid, ref, nom, sid, qte, seuil, etat),
            )
        self.conn.commit()

    def log(self, actor: sqlite3.Row | None, action: str, entity: str, details: dict | None = None) -> None:
        self.conn.execute(
            """
            INSERT INTO activity_logs (actor_id, actor_name, action, entity, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                actor["id"] if actor else None,
                actor["nom"] if actor else "Système",
                action,
                entity,
                json.dumps(details or {}, ensure_ascii=False),
                utc_now(),
            ),
        )
        self.conn.commit()

    def signup_agent(self, nom: str, email: str, password: str, service_id: str = "srv-terrain") -> str:
        uid = f"agt-{uuid.uuid4().hex[:8]}"
        salt = make_salt()
        self.conn.execute(
            """
            INSERT INTO profiles (id, nom, email, role, service_id, active, salt, password_hash, created_at)
            VALUES (?, ?, ?, 'agent', ?, 0, ?, ?, ?)
            """,
            (uid, nom.strip(), email.strip().lower(), service_id, salt, hash_password(password, salt), utc_now()),
        )
        self.conn.commit()
        self.log(None, "REGISTER_AGENT", "profiles", {"id": uid, "email": email.strip().lower()})
        return uid

    def login(self, email: str, password: str) -> dict:
        row = self.conn.execute("SELECT * FROM profiles WHERE email = ?", (email.strip().lower(),)).fetchone()
        if not row or row["deleted_at"] is not None:
            return {"ok": False, "error": "Compte introuvable ou supprimé."}
        if not row["active"]:
            return {"ok": False, "error": "Compte en attente de validation ou suspendu."}
        if not verify_password(password, row["salt"], row["password_hash"]):
            return {"ok": False, "error": "Mot de passe incorrect."}

        token = secrets.token_urlsafe(24)
        now = utc_now()
        self.conn.execute("INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)", (token, row["id"], now))
        self.conn.execute("UPDATE profiles SET last_seen_at = ? WHERE id = ?", (now, row["id"]))
        self.conn.commit()
        user = self.conn.execute("SELECT * FROM profiles WHERE id = ?", (row["id"],)).fetchone()
        self.log(user, "LOGIN", "auth")
        return {"ok": True, "token": token, "profile": dict(user)}

    def verify_session(self, token: str) -> dict:
        sess = self.conn.execute("SELECT * FROM sessions WHERE token = ? AND revoked_at IS NULL", (token,)).fetchone()
        if not sess:
            return {"valid": False, "reason": "Session invalide ou révoquée."}
        user = self.conn.execute("SELECT * FROM profiles WHERE id = ?", (sess["user_id"],)).fetchone()
        if not user or user["deleted_at"] is not None or not user["active"]:
            return {"valid": False, "reason": "Compte inactif ou supprimé."}
        if user["force_logout_at"] and user["force_logout_at"] > sess["created_at"]:
            self.conn.execute("UPDATE sessions SET revoked_at = ? WHERE token = ?", (utc_now(), token))
            self.conn.commit()
            return {"valid": False, "reason": "Déconnecté à distance par l'administrateur."}
        return {"valid": True, "profile": dict(user)}

    def register_token(self, user_id: str, token: str, platform: str = "android") -> None:
        self.conn.execute(
            """
            INSERT INTO device_tokens (id, user_id, token, platform, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(token) DO UPDATE SET user_id = excluded.user_id, updated_at = excluded.updated_at
            """,
            (f"tok-{uuid.uuid4().hex[:8]}", user_id, token, platform, utc_now()),
        )
        self.conn.commit()

    def add_recette(self, token: str, libelle: str, montant: float, statut: str = "Encaissée") -> str:
        s = self.verify_session(token)
        if not s["valid"]:
            raise PermissionError(s["reason"])
        user = self.conn.execute("SELECT * FROM profiles WHERE id = ?", (s["profile"]["id"],)).fetchone()
        rid = f"rec-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        self.conn.execute(
            """
            INSERT INTO recettes (id, agent_id, service_id, date_recette, libelle, montant, statut, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (rid, user["id"], user["service_id"], now[:10], libelle, float(montant), statut, now),
        )
        self.conn.commit()
        self.log(user, "CREATE_RECETTE", "recettes", {"id": rid, "libelle": libelle, "montant": montant})
        return rid

    def list_recettes(self, token: str) -> list[dict]:
        s = self.verify_session(token)
        if not s["valid"]:
            raise PermissionError(s["reason"])
        prof = s["profile"]
        if prof["role"] == "admin":
            rows = self.conn.execute("SELECT * FROM recettes ORDER BY created_at DESC").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM recettes WHERE agent_id = ? ORDER BY created_at DESC", (prof["id"],)).fetchall()
        return [dict(r) for r in rows]

    def list_stocks(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM materiels ORDER BY ref").fetchall()]

    def list_services(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM services ORDER BY nom").fetchall()]

    def list_messages(self, token: str) -> list[dict]:
        s = self.verify_session(token)
        if not s["valid"]:
            raise PermissionError(s["reason"])
        prof = s["profile"]
        rows = self.conn.execute(
            """
            SELECT m.*, CASE WHEN mr.user_id IS NULL THEN 0 ELSE 1 END AS is_read
            FROM messages m
            LEFT JOIN message_reads mr ON mr.message_id = m.id AND mr.user_id = ?
            WHERE ? = 'admin' OR m.target_type = 'ALL' OR m.service_id = ?
            ORDER BY m.created_at DESC
            """,
            (prof["id"], prof["role"], prof["service_id"]),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_read(self, token: str, message_id: str) -> None:
        s = self.verify_session(token)
        if not s["valid"]:
            raise PermissionError(s["reason"])
        user = self.conn.execute("SELECT * FROM profiles WHERE id = ?", (s["profile"]["id"],)).fetchone()
        self.conn.execute(
            "INSERT OR IGNORE INTO message_reads (message_id, user_id, read_at) VALUES (?, ?, ?)",
            (message_id, user["id"], utc_now()),
        )
        self.conn.commit()
        self.log(user, "READ_MESSAGE", "messages", {"message_id": message_id})

    def _require_admin(self, token: str) -> sqlite3.Row:
        s = self.verify_session(token)
        if not s["valid"] or s["profile"]["role"] != "admin":
            raise PermissionError("Accès administrateur requis.")
        return self.conn.execute("SELECT * FROM profiles WHERE id = ?", (s["profile"]["id"],)).fetchone()

    def list_agents(self, admin_token: str) -> list[dict]:
        self._require_admin(admin_token)
        rows = self.conn.execute(
            "SELECT id, nom, email, role, service_id, active, force_logout_at, last_seen_at, created_at FROM profiles WHERE deleted_at IS NULL ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def set_agent_active(self, admin_token: str, target_user_id: str, active: bool) -> None:
        admin = self._require_admin(admin_token)
        self.conn.execute("UPDATE profiles SET active = ? WHERE id = ?", (1 if active else 0, target_user_id))
        self.conn.commit()
        self.log(admin, "ACTIVATE_USER" if active else "SUSPEND_USER", "profiles", {"target": target_user_id})

    def force_logout(self, admin_token: str, target_user_id: str) -> None:
        admin = self._require_admin(admin_token)
        now = utc_now()
        self.conn.execute("UPDATE profiles SET force_logout_at = ? WHERE id = ?", (now, target_user_id))
        self.conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, target_user_id))
        self.conn.commit()
        self.log(admin, "FORCE_LOGOUT", "profiles", {"target": target_user_id})

    def delete_agent(self, admin_token: str, target_user_id: str) -> None:
        admin = self._require_admin(admin_token)
        if admin["id"] == target_user_id:
            raise ValueError("Impossible de supprimer votre propre compte admin.")
        now = utc_now()
        self.conn.execute("UPDATE profiles SET active = 0, deleted_at = ? WHERE id = ?", (now, target_user_id))
        self.conn.execute("UPDATE sessions SET revoked_at = ? WHERE user_id = ?", (now, target_user_id))
        self.conn.execute("DELETE FROM device_tokens WHERE user_id = ?", (target_user_id,))
        self.conn.commit()
        self.log(admin, "DELETE_USER", "profiles", {"target": target_user_id})

    def broadcast(self, admin_token: str, titre: str, corps: str, target_type: str = "ALL", service_id: str | None = None) -> dict:
        admin = self._require_admin(admin_token)
        mid = f"msg-{uuid.uuid4().hex[:8]}"
        self.conn.execute(
            """
            INSERT INTO messages (id, titre, corps, target_type, service_id, sender_id, sender_name, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (mid, titre, corps, target_type, service_id, admin["id"], admin["nom"], utc_now()),
        )
        sql = """
            SELECT dt.token FROM device_tokens dt
            JOIN profiles p ON p.id = dt.user_id
            WHERE p.role = 'agent' AND p.active = 1 AND p.deleted_at IS NULL
        """
        params: list = []
        if target_type == "SERVICE" and service_id:
            sql += " AND p.service_id = ?"
            params.append(service_id)
        tokens = [r["token"] for r in self.conn.execute(sql, params).fetchall()]
        self.conn.commit()
        self.log(admin, "BROADCAST_MESSAGE", "messages", {"id": mid, "titre": titre, "tokens": len(tokens)})
        return {"message_id": mid, "push_targets": len(tokens)}

    def list_logs(self, admin_token: str, limit: int = 20) -> list[dict]:
        self._require_admin(admin_token)
        return [dict(r) for r in self.conn.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
