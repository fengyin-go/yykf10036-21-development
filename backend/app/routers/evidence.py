"""释读证据包路由：从结题申请导出、上传收件、核对范围、更正与重发凭据。

固定前缀 /api/evidence 必须在通用资源路由 /api/{module} 之前注册。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.services.evidence import EvidenceError, evidence_service

router = APIRouter(prefix="/api/evidence", tags=["释读证据包"])


class CorrectionPayload(BaseModel):
    page: str | None = None
    sample_no: str | None = None
    reason: str = ""


class CredentialPayload(BaseModel):
    attachment_key: str = Field(min_length=1)


def _fail(error: EvidenceError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(error))


@router.get("/research/{research_id}/package")
def download_package(research_id: int) -> Response:
    """从结题申请导出释读证据包（zip）：manifest.json + 合规档案文件。"""
    try:
        payload, filename = evidence_service.build_package_zip(research_id)
    except EvidenceError as error:
        raise _fail(error) from error
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/research/{research_id}/manifest")
def package_manifest(research_id: int) -> dict[str, Any]:
    """预览证据包清单，不下载文件。"""
    try:
        manifest = evidence_service.build_manifest(research_id)
    except EvidenceError as error:
        raise _fail(error) from error
    return {
        **{key: value for key, value in manifest.items() if key != "entries"},
        "entries": [{key: value for key, value in entry.items() if key != "_payload"}
                    for entry in manifest["entries"]],
    }


@router.get("/research/{research_id}/scope")
def research_scope(research_id: int) -> dict[str, Any]:
    """研究维度的收件范围：哪些已核收、哪些待补、哪些冲突。"""
    try:
        return evidence_service.scope(research_id)
    except EvidenceError as error:
        raise _fail(error) from error


@router.get("/archive/{archive_id}/scope")
def archive_scope(archive_id: int) -> dict[str, Any]:
    """档案维度反查：报销该档案的研究与收件状态。"""
    try:
        return evidence_service.archive_scope(archive_id)
    except EvidenceError as error:
        raise _fail(error) from error


@router.post("/research/{research_id}/receive")
async def receive_package(research_id: int, request: Request) -> dict[str, Any]:
    """上传同一证据包（或补正后的版本），逐附件受理，每项只正式受理一次。

    请求体直接承载 zip 字节或 JSON 清单；不依赖 python-multipart，
    前端用 Blob 原样上传，脚本用 curl --data-binary 即可。
    """
    raw = await request.body()
    if not raw:
        raise HTTPException(status_code=400, detail="证据包内容为空")
    try:
        return evidence_service.receive_package(raw, expected_research_id=research_id)
    except EvidenceError as error:
        raise _fail(error) from error


@router.post("/archive/{archive_id}/correct")
def correct_archive(archive_id: int, payload: CorrectionPayload) -> dict[str, Any]:
    """更正档案图页位置/采样编号；已受理回执冻结原值，不被改写。"""
    try:
        return evidence_service.correct_archive(
            archive_id, payload.page, payload.sample_no, payload.reason)
    except EvidenceError as error:
        raise _fail(error) from error


@router.post("/research/{research_id}/credentials")
def regenerate_credentials(
        research_id: int, payload: CredentialPayload) -> dict[str, Any]:
    """为无合规来源的附件重新生成交付凭据。"""
    try:
        return evidence_service.regenerate_credentials(research_id, payload.attachment_key)
    except EvidenceError as error:
        raise _fail(error) from error
