"""释读证据包领域服务。

研究课题结题时，按引用关系把已有档案打包成可下载的“释读证据包”。
档案员收件时以包内图页位置与编号逐笔核对，受理结果回写研究待办。

几个硬约束都在这里集中实现：
- 包内只放本研究实际引用、且允许归档留存、且属于本件文物的档案；
- 同一研究同一附件只正式受理一次（并发上传用进程内锁串行化）；
- 回执冻结受理当时的图页位置与编号，之后档案更正编号不回写旧回执；
- 无合规来源的引用仍留在待补清单里，可为对应附件重新生成交付凭据。
"""
from __future__ import annotations

import hashlib
import io
import json
import threading
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from app.store import store

CITATION_MODULE = "_evidence_citation"
RECEIPT_MODULE = "_evidence_receipt"
CONFLICT_MODULE = "_evidence_conflict"
CREDENTIAL_MODULE = "_evidence_credential"
PACKAGE_MODULE = "_evidence_package"
CORRECTION_MODULE = "_evidence_correction"

ALLOWED_RETENTION = "允许"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class EvidenceError(Exception):
    """可直接回给调用方的业务错误。"""


class EvidenceService:
    """证据包生成、收件受理、回执冻结和收件范围核对。"""

    def __init__(self) -> None:
        # FastAPI 同步端点在线程池里执行，上传受理必须串行，避免同一附件被并发重复受理。
        self._lock = threading.Lock()

    # ---------- 基础查询 ----------

    def _research(self, research_id: int) -> dict[str, Any]:
        entry = store.find("research", research_id)
        if entry is None:
            raise EvidenceError(f"研究课题 {research_id} 不存在或已归档")
        return entry

    def _citations(self, research_id: int) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(CITATION_MODULE)
            if int(row.get("research_id", 0)) == research_id
        ]

    def _archive(self, archive_id: int) -> dict[str, Any] | None:
        return store.find("archive_doc", archive_id)

    def _receipts(self, research_id: int | None = None) -> list[dict[str, Any]]:
        rows = store.rows(RECEIPT_MODULE)
        if research_id is None:
            return rows
        return [row for row in rows if int(row.get("research_id", 0)) == research_id]

    def _receipt_for(self, research_id: int, attachment_key: str, archive_id: int) -> dict[str, Any] | None:
        for row in self._receipts(research_id):
            if row.get("attachment_key") == attachment_key and int(row.get("archive_id", 0)) == archive_id:
                return row
        return None

    def _conflict_for(self, research_id: int, attachment_key: str, archive_id: int) -> dict[str, Any] | None:
        for row in store.rows(CONFLICT_MODULE):
            if (int(row.get("research_id", 0)) == research_id
                    and row.get("attachment_key") == attachment_key
                    and int(row.get("archive_id", 0)) == archive_id):
                return row
        return None

    def _clear_conflict(self, research_id: int, attachment_key: str, archive_id: int) -> None:
        rows = store.rows(CONFLICT_MODULE)
        for row in list(rows):
            if (int(row.get("research_id", 0)) == research_id
                    and row.get("attachment_key") == attachment_key
                    and int(row.get("archive_id", 0)) == archive_id):
                rows.remove(row)

    def _credential_for(self, citation_id: int) -> dict[str, Any] | None:
        for row in store.rows(CREDENTIAL_MODULE):
            if int(row.get("citation_id", 0)) == citation_id:
                return row
        return None

    # ---------- 来源合规 ----------

    def _compliance(self, citation: dict[str, Any], research: dict[str, Any]) -> tuple[bool, str]:
        """判断一条引用能否进入证据包，并给出可读的排除原因。"""
        archive = self._archive(int(citation.get("archive_id", 0)))
        if archive is None:
            return False, "引用的档案不存在或已销毁"
        if str(archive.get("关联文物", "")) != str(research.get("研究文物", "")):
            return False, "关联文物与本研究不一致，另件文物的档案不得随包下载"
        if str(archive.get("归档留存", ALLOWED_RETENTION)) != ALLOWED_RETENTION:
            return False, "该档案未获归档留存批准"
        if str(archive.get("status", "")) in ("已注销", "已弃用"):
            return False, "档案已注销或弃用"
        return True, ""

    def _page_of(self, archive: dict[str, Any]) -> str:
        return str(archive.get("图页位置", "") or "")

    def _sample_of(self, archive: dict[str, Any]) -> str:
        return str(archive.get("采样编号", "") or "")

    # ---------- 证据包生成 ----------

    def build_manifest(self, research_id: int) -> dict[str, Any]:
        research = self._research(research_id)
        citations = self._citations(research_id)
        entries: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        seen_files: set[str] = set()
        for citation in citations:
            archive = self._archive(int(citation.get("archive_id", 0)))
            compliant, reason = self._compliance(citation, research)
            if not compliant or archive is None:
                skipped.append({
                    "attachment_key": citation.get("attachment_key"),
                    "segment": citation.get("segment"),
                    "citation_id": citation.get("id"),
                    "reason": reason,
                })
                continue
            file_name = f"files/{archive.get('档案编号')}.json"
            if file_name in seen_files:
                continue
            seen_files.add(file_name)
            file_payload = {
                "archive_id": archive.get("id"),
                "档案编号": archive.get("档案编号"),
                "档案类型": archive.get("档案类型"),
                "关联文物": archive.get("关联文物"),
                "图页位置": self._page_of(archive),
                "采样编号": self._sample_of(archive),
                "归档留存": archive.get("归档留存", ALLOWED_RETENTION),
                "档案状态": archive.get("档案状态"),
            }
            digest = hashlib.sha256(_canonical(file_payload).encode("utf-8")).hexdigest()
            entries.append({
                "attachment_key": citation.get("attachment_key"),
                "segment": citation.get("segment"),
                "citation_id": citation.get("id"),
                "archive_id": archive.get("id"),
                "archive_no": archive.get("档案编号"),
                "page": self._page_of(archive),
                "sample_no": self._sample_of(archive),
                "retention": ALLOWED_RETENTION,
                "verified": bool(citation.get("verified")),
                "file": file_name,
                "sha256": digest,
                "_payload": file_payload,
            })

        core = {
            "research_id": research_id,
            "relic": research.get("研究文物"),
            "entries": [
                {key: entry.get(key) for key in
                 ("attachment_key", "archive_id", "archive_no", "page", "sample_no", "sha256")}
                for entry in entries
            ],
        }
        package_no = f"EP-{research_id}-{hashlib.sha256(_canonical(core).encode('utf-8')).hexdigest()[:16]}"
        return {
            "package_no": package_no,
            "research_id": research_id,
            "research_title": research.get("研究课题"),
            "relic": research.get("研究文物"),
            "created_at": _now(),
            "revision": sum(1 for row in store.rows(PACKAGE_MODULE)
                            if int(row.get("research_id", 0)) == research_id) + 1,
            "entries": entries,
            "skipped": skipped,
        }

    def build_package_zip(self, research_id: int) -> tuple[bytes, str]:
        manifest = self.build_manifest(research_id)
        public_manifest = {key: value for key, value in manifest.items() if key != "entries"}
        public_manifest["entries"] = [
            {key: value for key, value in entry.items() if key != "_payload"}
            for entry in manifest["entries"]
        ]
        buffer = io.BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as bundle:
            bundle.writestr("manifest.json", json.dumps(public_manifest, ensure_ascii=False, indent=2))
            for entry in manifest["entries"]:
                bundle.writestr(entry["file"], json.dumps(entry["_payload"], ensure_ascii=False, indent=2))
        filename = f"research-{research_id}-evidence-package.zip"
        return buffer.getvalue(), filename

    # ---------- 收件受理 ----------

    def _load_manifest(self, raw: bytes) -> dict[str, Any]:
        """接受 zip 包或 JSON 清单，返回 manifest 字典。"""
        try:
            if raw[:2] == b"PK":
                with ZipFile(io.BytesIO(raw)) as bundle:
                    manifest = json.loads(bundle.read("manifest.json"))
            else:
                payload = json.loads(raw.decode("utf-8"))
                manifest = payload.get("manifest", payload)
        except (KeyError, ValueError, OSError, json.JSONDecodeError) as exc:
            raise EvidenceError(f"证据包内容无法解析：{exc}") from exc
        if not isinstance(manifest, dict) or not isinstance(manifest.get("entries"), list):
            raise EvidenceError("证据包清单缺少 entries 附件列表")
        return manifest

    def receive_package(self, raw: bytes, expected_research_id: int | None = None) -> dict[str, Any]:
        manifest = self._load_manifest(raw)
        research_id = int(manifest.get("research_id", 0) or 0)
        if research_id <= 0:
            raise EvidenceError("证据包清单缺少 research_id")
        if expected_research_id is not None and research_id != expected_research_id:
            raise EvidenceError("证据包清单与研究课题不匹配")
        research = self._research(research_id)
        package_no = str(manifest.get("package_no") or "")

        with self._lock:
            accepted: list[dict[str, Any]] = []
            duplicated: list[dict[str, Any]] = []
            conflicts: list[dict[str, Any]] = []
            rejected: list[dict[str, Any]] = []

            for entry in manifest["entries"]:
                if not isinstance(entry, dict):
                    rejected.append({"reason": "附件条目格式不正确"})
                    continue
                attachment_key = str(entry.get("attachment_key") or "")
                archive_id = int(entry.get("archive_id", 0) or 0)
                citation = next(
                    (row for row in self._citations(research_id)
                     if row.get("attachment_key") == attachment_key
                     and int(row.get("archive_id", 0)) == archive_id),
                    None,
                )
                if citation is None:
                    rejected.append({
                        "attachment_key": attachment_key, "archive_id": archive_id,
                        "reason": "本次研究没有引用这笔档案，不能纳入收件范围",
                    })
                    continue

                existing = self._receipt_for(research_id, attachment_key, archive_id)
                if existing is not None:
                    # 已正式受理的附件不再重复受理，也不拿新包改写旧回执。
                    duplicated.append(existing)
                    continue

                archive = self._archive(archive_id)
                compliant, reason = self._compliance(citation, research)
                if not compliant or archive is None:
                    conflicts.append({
                        "attachment_key": attachment_key,
                        "archive_id": archive_id,
                        "archive_no": archive.get("档案编号") if archive else None,
                        "reason": reason,
                    })
                    continue

                expected_page = str(entry.get("page", ""))
                expected_sample = str(entry.get("sample_no", ""))
                current_page = self._page_of(archive)
                current_sample = self._sample_of(archive)
                if expected_page != current_page or expected_sample != current_sample:
                    conflict = {
                        "id": max((int(row.get("id", 0)) for row in store.rows(CONFLICT_MODULE)), default=0) + 1,
                        "research_id": research_id,
                        "attachment_key": attachment_key,
                        "archive_id": archive_id,
                        "archive_no": archive.get("档案编号"),
                        "package_page": expected_page,
                        "package_sample_no": expected_sample,
                        "current_page": current_page,
                        "current_sample_no": current_sample,
                        "reason": "包内图页位置或采样编号与档案当前值不一致，须补正后重新交付",
                        "detected_at": _now(),
                    }
                    rows = store.rows(CONFLICT_MODULE)
                    rows[:] = [row for row in rows if not (
                        int(row.get("research_id", 0)) == research_id
                        and row.get("attachment_key") == attachment_key
                        and int(row.get("archive_id", 0)) == archive_id)]
                    rows.append(conflict)
                    conflicts.append(conflict)
                    continue

                receipt = {
                    "id": max((int(row.get("id", 0)) for row in store.rows(RECEIPT_MODULE)), default=0) + 1,
                    "research_id": research_id,
                    "package_no": package_no,
                    "attachment_key": attachment_key,
                    "segment": citation.get("segment"),
                    "archive_id": archive_id,
                    "archive_no": archive.get("档案编号"),
                    "page_snapshot": current_page,
                    "sample_no_snapshot": current_sample,
                    "accepted_at": _now(),
                    "status": "已核收",
                }
                store.rows(RECEIPT_MODULE).append(receipt)
                self._clear_conflict(research_id, attachment_key, archive_id)
                accepted.append(receipt)

            package_record = {
                "id": max((int(row.get("id", 0)) for row in store.rows(PACKAGE_MODULE)), default=0) + 1,
                "package_no": package_no,
                "research_id": research_id,
                "revision": manifest.get("revision"),
                "digest": hashlib.sha256(raw).hexdigest(),
                "uploaded_at": _now(),
                "accepted": len(accepted),
                "duplicated": len(duplicated),
                "conflicts": len(conflicts),
            }
            store.rows(PACKAGE_MODULE).append(package_record)

            scope = self._scope(research_id)
            self._write_back_todo(research, scope, package_no)

        return {
            "ok": not conflicts and not rejected,
            "message": self._receipt_message(accepted, duplicated, conflicts, rejected),
            "package_no": package_no,
            "research_id": research_id,
            "accepted": accepted,
            "duplicated": duplicated,
            "conflicts": conflicts,
            "rejected": rejected,
            "scope": scope,
        }

    def _receipt_message(self, accepted: list, duplicated: list, conflicts: list, rejected: list) -> str:
        parts = [f"新受理 {len(accepted)} 项"]
        if duplicated:
            parts.append(f"重复上传跳过 {len(duplicated)} 项（沿用原回执）")
        if conflicts:
            parts.append(f"图页/编号冲突 {len(conflicts)} 项待补正")
        if rejected:
            parts.append(f"不在引用范围 {len(rejected)} 项")
        return "，".join(parts)

    # ---------- 回写研究待办 ----------

    def _todo_text(self, scope: dict[str, Any]) -> str:
        pending = scope["pending"]
        if scope["archivable"]:
            return "释读证据包收件范围已覆盖，可办理结题归档"
        if pending:
            names = "、".join(item["archive_no"] or item["attachment_key"] for item in pending)
            return f"释读证据包仍有 {len(pending)} 笔引用待补：{names}"
        return "释读证据包已收件，等待档案归档核对"

    def _write_back_todo(self, research: dict[str, Any], scope: dict[str, Any], package_no: str) -> None:
        scope["todo"] = self._todo_text(scope)
        research["证据包编号"] = package_no
        research["证据包收件状态"] = scope["receipt_status"]
        research["待补引用"] = "、".join(
            item["archive_no"] or item["attachment_key"] for item in scope["pending"]) or "无"
        research["研究待办"] = scope["todo"]

    # ---------- 收件范围 ----------

    def _citation_status(self, citation: dict[str, Any], research: dict[str, Any]) -> dict[str, Any]:
        archive = self._archive(int(citation.get("archive_id", 0)))
        compliant, reason = self._compliance(citation, research)
        receipt = None
        if archive is not None:
            receipt = self._receipt_for(int(citation.get("research_id", 0)),
                                        str(citation.get("attachment_key")), int(archive.get("id", 0)))
        conflict = None
        if archive is not None:
            conflict = self._conflict_for(int(citation.get("research_id", 0)),
                                          str(citation.get("attachment_key")), int(archive.get("id", 0)))
        credential = self._credential_for(int(citation.get("id", 0)))
        stale = False
        if receipt and archive is not None:
            stale = (receipt.get("page_snapshot") != self._page_of(archive)
                     or receipt.get("sample_no_snapshot") != self._sample_of(archive))

        if receipt is not None:
            status = "已核收"
        elif conflict is not None:
            status = "冲突待补正"
        elif not compliant:
            status = "凭据已重发" if credential else "无合规来源"
        else:
            status = "待补"
        required = bool(citation.get("required", compliant))
        pending = required and receipt is None

        return {
            "citation_id": citation.get("id"),
            "attachment_key": citation.get("attachment_key"),
            "segment": citation.get("segment"),
            "archive_id": archive.get("id") if archive else citation.get("archive_id"),
            "archive_no": archive.get("档案编号") if archive else None,
            "page": self._page_of(archive) if archive else "",
            "sample_no": self._sample_of(archive) if archive else "",
            "required": required,
            "compliant": compliant,
            "excluded_reason": reason,
            "status": status,
            "stale": stale,
            "receipt": receipt,
            "conflict": conflict,
            "credential": credential,
            "verified": bool(citation.get("verified")),
            "note": citation.get("note"),
            "pending": pending,
        }

    def _scope(self, research_id: int) -> dict[str, Any]:
        research = self._research(research_id)
        citations = self._citations(research_id)
        grouped: dict[str, dict[str, Any]] = {}
        for citation in citations:
            item = self._citation_status(citation, research)
            key = str(citation.get("attachment_key"))
            attachment = grouped.setdefault(key, {
                "attachment_key": key,
                "segment": citation.get("segment"),
                "citations": [],
            })
            attachment["citations"].append(item)

        required_total = sum(1 for attachment in grouped.values()
                             for item in attachment["citations"] if item["required"])
        received_required = sum(1 for attachment in grouped.values()
                                for item in attachment["citations"] if item["required"] and item["receipt"])
        pending = [
            {key: item.get(key) for key in
             ("citation_id", "attachment_key", "segment", "archive_id", "archive_no", "page", "sample_no", "status")}
            for attachment in grouped.values()
            for item in attachment["citations"] if item["pending"]
        ]
        conflicts = [
            {key: item.get(key) for key in
             ("citation_id", "attachment_key", "segment", "archive_id", "archive_no", "status")}
            | {"conflict": item["conflict"]}
            for attachment in grouped.values()
            for item in attachment["citations"] if item["conflict"]
        ]
        receipts = self._receipts(research_id)
        if receipts:
            receipt_status = "已收齐" if not pending else "部分收件"
        else:
            receipt_status = "待收件"

        return {
            "research_id": research_id,
            "research_title": research.get("研究课题"),
            "relic": research.get("研究文物"),
            "research_status": research.get("status"),
            "package_no": research.get("证据包编号"),
            "attachments": list(grouped.values()),
            "required_total": required_total,
            "received_required": received_required,
            "receipt_status": receipt_status,
            "pending": pending,
            "conflicts": conflicts,
            "archivable": required_total > 0 and received_required == required_total,
            "todo": research.get("研究待办", ""),
        }

    def scope(self, research_id: int) -> dict[str, Any]:
        return self._scope(research_id)

    def archive_scope(self, archive_id: int) -> dict[str, Any]:
        archive = self._archive(archive_id)
        if archive is None:
            raise EvidenceError(f"档案 {archive_id} 不存在")
        items: list[dict[str, Any]] = []
        for citation in store.rows(CITATION_MODULE):
            if int(citation.get("archive_id", 0)) != archive_id:
                continue
            research = store.find("research", int(citation.get("research_id", 0)))
            if research is None:
                continue
            item = self._citation_status(citation, research)
            item["research_id"] = research.get("id")
            item["research_title"] = research.get("研究课题")
            items.append(item)
        return {
            "archive_id": archive_id,
            "archive_no": archive.get("档案编号"),
            "relic": archive.get("关联文物"),
            "page": self._page_of(archive),
            "sample_no": self._sample_of(archive),
            "citations": items,
            "received": all(item["status"] == "已核收" for item in items) if items else False,
            "pending_count": sum(1 for item in items if item["pending"]),
        }

    # ---------- 更正与凭据 ----------

    def correct_archive(self, archive_id: int, page: str | None, sample_no: str | None,
                        reason: str = "") -> dict[str, Any]:
        archive = self._archive(archive_id)
        if archive is None:
            raise EvidenceError(f"档案 {archive_id} 不存在")
        before = {"图页位置": self._page_of(archive), "采样编号": self._sample_of(archive)}
        with self._lock:
            if page is not None:
                archive["图页位置"] = page
            if sample_no is not None:
                archive["采样编号"] = sample_no
            store.rows(CORRECTION_MODULE).append({
                "id": max((int(row.get("id", 0)) for row in store.rows(CORRECTION_MODULE)), default=0) + 1,
                "archive_id": archive_id,
                "before": before,
                "after": {"图页位置": self._page_of(archive), "采样编号": self._sample_of(archive)},
                "reason": reason,
                "corrected_at": _now(),
                "receipts_unchanged": sum(1 for row in store.rows(RECEIPT_MODULE)
                                          if int(row.get("archive_id", 0)) == archive_id),
            })
        return {
            "ok": True,
            "message": "档案编号已更正；已受理回执保留原图页位置与编号，不回写旧回执",
            "archive": archive,
            "before": before,
            "after": {"图页位置": self._page_of(archive), "采样编号": self._sample_of(archive)},
            "receipts_unchanged": sum(1 for row in store.rows(RECEIPT_MODULE)
                                      if int(row.get("archive_id", 0)) == archive_id),
        }

    def regenerate_credentials(self, research_id: int, attachment_key: str) -> dict[str, Any]:
        research = self._research(research_id)
        citations = [row for row in self._citations(research_id)
                     if row.get("attachment_key") == attachment_key]
        if not citations:
            raise EvidenceError(f"研究 {research_id} 没有附件 {attachment_key}")
        eligible = []
        for citation in citations:
            compliant, reason = self._compliance(citation, research)
            if compliant:
                continue
            archive = self._archive(int(citation.get("archive_id", 0)))
            if archive is None:
                eligible.append((citation, reason))
                continue
            if str(archive.get("关联文物", "")) != str(research.get("研究文物", "")):
                # 另件文物的档案即使补凭据也不能进入本研究的归档范围。
                raise EvidenceError(
                    f"附件 {attachment_key} 引用的档案 {archive.get('档案编号')} 属于另件文物"
                    "，不能通过交付凭据转入本研究归档")
            eligible.append((citation, reason))
        if not eligible:
            raise EvidenceError("该附件引用的档案均有合规来源，无需重新生成交付凭据")
        issued = []
        with self._lock:
            for citation, reason in eligible:
                existing = self._credential_for(int(citation.get("id", 0)))
                if existing is not None:
                    issued.append(existing)
                    continue
                credential = {
                    "id": max((int(row.get("id", 0)) for row in store.rows(CREDENTIAL_MODULE)), default=0) + 1,
                    "research_id": research_id,
                    "attachment_key": attachment_key,
                    "citation_id": citation.get("id"),
                    "archive_id": citation.get("archive_id"),
                    "token": f"CRED-{uuid4().hex[:12].upper()}",
                    "reason": reason,
                    "issued_at": _now(),
                    "status": "已生成",
                }
                store.rows(CREDENTIAL_MODULE).append(credential)
                citation["credential_token"] = credential["token"]
                issued.append(credential)
        return {
            "ok": True,
            "message": f"已为附件 {attachment_key} 生成 {len(issued)} 份交付凭据",
            "research_id": research_id,
            "attachment_key": attachment_key,
            "credentials": issued,
        }


evidence_service = EvidenceService()
