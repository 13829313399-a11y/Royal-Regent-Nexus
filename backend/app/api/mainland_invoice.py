"""Online generation only: private templates, no invoice uploads or ledger writes."""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import get_db
from app.services.auth import AuthContext, can, get_current_user

router = APIRouter(prefix="/api/mainland-invoices", tags=["mainland-invoices"])
Factory = Literal["huakang-a", "huakang-b", "huakang-c", "huakang-d", "huaxing", "huadeng"]
PERMISSION = "mainland_invoice:generate"
NO_STORE = {"Cache-Control": "no-store, private", "X-Content-Type-Options": "nosniff"}

# The legacy engine paths are identifiers, never public static URLs.
TEMPLATES = {
    "huakang-a": {
        "a-zuru": ("hka-tpl", "华康A-zuru.xlsx"),
        "a-headstart": ("hka-tpl", "华康A-Headstart.xlsx"),
        "a-360": ("hka-tpl", "华康A-360.xlsx"),
        "a-green-toys": ("hka-tpl", "华康A-GT.xlsx"),
        "a-magic-time": ("hka-tpl", "华康A-适时达.xlsx"),
        "a-strottman": ("hka-tpl", "华康A-建文.xlsx"),
    },
    "huakang-b": {
        "b-trade": ("hkb-tpl", "华康B贸易.xlsx"),
        "b-international": ("hkb-tpl", "华康B国际.xlsx"),
    },
    "huakang-d": {
        "d-zuru": ("hkd-tpl", "华康D-ZURU.xlsx"),
        "d-jazwares": ("hkd-tpl", "华康D-Jazwares.xlsx"),
        "d-strottman": ("hkd-tpl", "华康D-建文.xlsx"),
        "d-maxx": ("hkd-tpl", "华康D-MAXX.xlsx"),
        "d-index": ("hkd-tpl", "华康D-Index.xlsx"),
        "d-seasons-huijie": ("hkd-tpl", "华康D-思信（辉捷）.xlsx"),
        "d-seasons-kangyi": ("hkd-tpl", "华康D-思信（康宜）.xlsx"),
        "d-seasons-indonesia": ("hkd-tpl", "华康D-思信印尼（辉捷RRI）.xlsx"),
    },
    "huaxing": {
        "hx-buzz": ("hx-tpl", "华兴-buzz.xlsx"),
        "hx-edu": ("hx-tpl", "华兴-EDU.xlsx"),
        "hx-seasons": ("hx-tpl", "华兴-思信.xlsx"),
        "hx-hongkong": ("hx-tpl", "华兴-香港.xlsx"),
        "hx-international": ("hx-tpl", "华兴-国际.xlsx"),
        "hx-trade": ("hx-tpl", "华兴-贸易.xlsx"),
        "hx-extra-preprinted": ("hx-tpl", "华兴-其他款模费-打印纸.xlsx"),
        "hx-extra-international": ("hx-tpl", "华兴-其他款模费-国际.xlsx"),
        "hx-extra-trade": ("hx-tpl", "华兴-其他款模费-贸易.xlsx"),
        "hx-preprinted": ("hx-tpl", "华兴-套打.xlsx"),
    },
    "huadeng": {
        "hd-international-goods": ("hd-tpl", "华登-国际USD货款.xlsx"),
        "hd-international-goods-pt": ("hd-tpl", "华登-国际USD货款PT.xlsx"),
        "hd-international-other": ("hd-tpl", "华登-国际USD其它款.xlsx"),
        "hd-international-mold": ("hd-tpl", "华登-国际USD模款.xlsx"),
        "hd-products-usd-goods": ("hd-tpl", "华登-制品USD货款.xlsx"),
        "hd-products-usd-mold": ("hd-tpl", "华登-制品USD模款.xlsx"),
        "hd-products-usd-other": ("hd-tpl", "华登-制品USD其它款.xlsx"),
        "hd-products-hkd-goods": ("hd-tpl", "华登-制品HKD货款.xlsx"),
        "hd-products-hkd-mold": ("hd-tpl", "华登-制品HKD模款.xlsx"),
        "hd-products-hkd-other": ("hd-tpl", "华登-制品HKD其它款.xlsx"),
        "hd-far-east-goods": ("hd-tpl", "华登-远东USD货款.xlsx"),
        "hd-far-east-mold": ("hd-tpl", "华登-远东USD模款.xlsx"),
        "hd-far-east-other": ("hd-tpl", "华登-远东USD其它款.xlsx"),
        "hd-ledger": ("", "hdd-ledger-tpl.xlsx"),
    },
}


def require_access(db: Session, user: AuthContext, factory_id: Factory) -> None:
    # New financial module always honors canonical denies/catalog/account state,
    # even if the host keeps legacy/shadow mode for existing modules.
    if not can(user, PERMISSION, factory_id, "accounting"):
        raise HTTPException(403, "无本厂区会计部大陆发票权限", headers=NO_STORE)
    if not settings.mainland_invoice_enabled:
        raise HTTPException(503, "大陆发票模块尚未启用。请管理员核对私有模板挂载并开启 MAINLAND_INVOICE_ENABLED。", headers=NO_STORE)


def record_source(factory_id: Factory, legacy_d: bool) -> Factory:
    # Resolve the workbook format only AFTER authenticating the selected site.
    if legacy_d:
        if factory_id != "huakang-d":
            raise HTTPException(404, "此记录格式不可用", headers=NO_STORE)
        return "huakang-d"
    if factory_id == "huakang-c":
        return "huakang-a"
    if factory_id == "huakang-d":
        return "huakang-b"
    return factory_id


def template_file(source: Factory, template_id: str) -> Path:
    entry = TEMPLATES[source].get(template_id)
    if entry is None:
        raise HTTPException(404, "模板不存在", headers=NO_STORE)
    root = Path(settings.mainland_invoice_template_dir)
    file = root / source / entry[1]
    # Read-only private mount managed by the administrator. No path supplied by
    # the browser is joined to the filesystem; reject symlinks at every level.
    if not root.is_absolute() or any(p.is_symlink() for p in (file, *file.parents)):
        raise HTTPException(503, "私有模板目录配置无效", headers=NO_STORE)
    if not file.is_file():
        raise HTTPException(503, "当前记录所需的私有模板尚未安装完整，请管理员检查模板目录。", headers=NO_STORE)
    return file


@router.get("/context")
def context(
    response: Response,
    factory_id: Factory,
    legacy_d: bool = False,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    require_access(db, current_user, factory_id)
    source = record_source(factory_id, legacy_d)
    for key in TEMPLATES[source]:
        template_file(source, key)
    response.headers.update(NO_STORE)
    return {
        "factory_id": factory_id,
        "record_factory_id": source,
        "user_id": current_user.id,
        "employment_epoch": int((current_user.identity or {}).get("employment_epoch", 1)),
        "mode": "generate-download-only",
        "templates": {
            "/" + "/".join(part for part in (folder, name) if part): key
            for key, (folder, name) in TEMPLATES[source].items()
        },
    }


@router.get("/templates/{template_id}")
def read_template(
    template_id: str,
    factory_id: Factory,
    legacy_d: bool = False,
    db: Session = Depends(get_db),
    current_user: AuthContext = Depends(get_current_user),
):
    require_access(db, current_user, factory_id)
    source = record_source(factory_id, legacy_d)
    path = template_file(source, template_id)
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=path.name,
        headers=NO_STORE,
    )
