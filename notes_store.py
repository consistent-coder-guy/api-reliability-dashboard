"""MongoDB layer (Exp 8 + 9). Falls back to a JSON file if MongoDB is not running,
so the dashboard never crashes during a demo.
Collections:  incident_notes  (full CRUD from the dashboard)
              rejected_records (bad rows kept for audit)"""
import json
import logging
import uuid
from datetime import datetime

import pandas as pd

import config

log = logging.getLogger("pipeline")
FALLBACK = config.BASE / "data" / "notes_fallback.json"


class NoteStore:
    def __init__(self, client=None):
        self.backend = "json-file"
        try:
            if client is None:
                from pymongo import MongoClient
                client = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=1500)
                client.admin.command("ping")
            db = client[config.MONGO_DB]
            self.notes, self.rejected = db["incident_notes"], db["rejected_records"]
            self.backend = "mongodb"
        except Exception as exc:
            log.warning("MongoDB unavailable (%s) -> using JSON fallback", type(exc).__name__)

    def add(self, endpoint_key, author, text, severity):
        doc = {"endpoint_key": endpoint_key, "author": author, "text": text,
               "severity": severity, "created_at": datetime.utcnow().isoformat(timespec="seconds")}
        if self.backend == "mongodb":
            self.notes.insert_one(doc)
        else:
            doc["_id"] = uuid.uuid4().hex[:12]
            data = self._load(); data.append(doc); self._save(data)

    def list(self, endpoint_key=None):
        if self.backend == "mongodb":
            q = {"endpoint_key": endpoint_key} if endpoint_key else {}
            docs = list(self.notes.find(q).sort("created_at", -1))
            for d in docs:
                d["_id"] = str(d["_id"])
        else:
            docs = [d for d in self._load() if not endpoint_key or d["endpoint_key"] == endpoint_key]
            docs.sort(key=lambda d: d["created_at"], reverse=True)
        return pd.DataFrame(docs, columns=["_id", "endpoint_key", "severity", "author", "text", "created_at"])

    def update(self, note_id, text, severity):
        if self.backend == "mongodb":
            from bson import ObjectId
            self.notes.update_one({"_id": ObjectId(note_id)}, {"$set": {"text": text, "severity": severity}})
        else:
            data = self._load()
            for d in data:
                if d["_id"] == note_id:
                    d.update(text=text, severity=severity)
            self._save(data)

    def delete(self, note_id):
        if self.backend == "mongodb":
            from bson import ObjectId
            self.notes.delete_one({"_id": ObjectId(note_id)})
        else:
            self._save([d for d in self._load() if d["_id"] != note_id])

    def severity_counts(self):
        if self.backend == "mongodb":
            rows = list(self.notes.aggregate([{"$group": {"_id": "$severity", "count": {"$sum": 1}}},
                                              {"$sort": {"count": -1}}]))
            return pd.DataFrame([{"severity": r["_id"], "count": r["count"]} for r in rows])
        df = self.list()
        return df.groupby("severity").size().reset_index(name="count") if len(df) else pd.DataFrame(columns=["severity", "count"])

    def save_rejected(self, rejected: pd.DataFrame):
        if self.backend != "mongodb":
            return 0
        self.rejected.delete_many({})
        recs = rejected.astype(object).where(rejected.notna(), None).to_dict("records")
        if recs:
            self.rejected.insert_many(recs)
        return len(recs)

    def rejected_summary(self):
        if self.backend != "mongodb":
            return {}
        return {r["_id"]: r["count"] for r in self.rejected.aggregate(
            [{"$group": {"_id": "$reason", "count": {"$sum": 1}}}])}

    def _load(self):
        return json.loads(FALLBACK.read_text()) if FALLBACK.exists() else []

    def _save(self, data):
        FALLBACK.write_text(json.dumps(data, indent=2))
