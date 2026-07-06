from __future__ import annotations

import hashlib
import json
import mimetypes
import re
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml

from modules.providers.vault.base import BaseVaultProvider, VaultAttachment, VaultNote


WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)")
INLINE_TAG_RE = re.compile(r"(?<!\S)#([A-Za-z0-9/_-]+)")


class ObsidianVaultProvider(BaseVaultProvider):
    DISPLAY_NAME = "Obsidian"
    DESCRIPTION = "Read and optionally write notes from local, git-backed, or bridge-based Obsidian vaults."

    def _vault_root(self) -> Path:
        root = self.connection_config.get("root_path")
        if self.connection_mode == "git":
            root = self.connection_config.get("git_root_path") or root
        if not root:
            raise ValueError("Knowledge vault root_path is required for local/git modes")
        return Path(root).expanduser().resolve()

    def _iter_files(self, suffixes: Optional[set[str]] = None) -> List[Path]:
        root = self._vault_root()
        include = self.connection_config.get("include", []) or []
        exclude = self.connection_config.get("exclude", []) or []
        results: List[Path] = []
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if include and not any(fnmatch(relative, pattern) for pattern in include):
                continue
            if exclude and any(fnmatch(relative, pattern) for pattern in exclude):
                continue
            if suffixes and path.suffix.lower() not in suffixes:
                continue
            results.append(path)
        return results

    def _cursor_for(self, relative_path: str, modified_at: datetime, payload: bytes) -> str:
        digest = hashlib.sha1(payload).hexdigest()
        return f"{relative_path}:{int(modified_at.timestamp())}:{digest}"

    def _parse_note_content(self, relative_path: str, text: str, modified_at: datetime, created_at: Optional[datetime]) -> VaultNote:
        frontmatter: Dict[str, Any] = {}
        body = text
        if text.startswith("---\n"):
            parts = text.split("\n---\n", 1)
            if len(parts) == 2:
                try:
                    frontmatter = yaml.safe_load(parts[0][4:]) or {}
                except yaml.YAMLError:
                    frontmatter = {}
                body = parts[1]
        aliases = frontmatter.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        frontmatter_tags = frontmatter.get("tags") or []
        if isinstance(frontmatter_tags, str):
            frontmatter_tags = [frontmatter_tags]
        inline_tags = INLINE_TAG_RE.findall(body)
        wikilinks = [match.strip() for match in WIKILINK_RE.findall(body) if match.strip()]
        title = (
            frontmatter.get("title")
            or next((line.lstrip("# ").strip() for line in body.splitlines() if line.startswith("#")), None)
            or Path(relative_path).stem
        )
        payload = text.encode("utf-8")
        return VaultNote(
            path=relative_path,
            title=title,
            content=text,
            modified_at=modified_at,
            created_at=created_at,
            frontmatter=frontmatter,
            tags=sorted({str(tag).lstrip("#") for tag in [*frontmatter_tags, *inline_tags] if str(tag).strip()}),
            aliases=[str(alias) for alias in aliases if str(alias).strip()],
            wikilinks=wikilinks,
            cursor=self._cursor_for(relative_path, modified_at, payload),
        )

    def _http_request(self, path: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        bridge_url = self.connection_config.get("bridge_url")
        if not bridge_url:
            raise ValueError("bridge_url is required for plugin_api mode")
        api_key = self.connection_config.get("api_key")
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        request = Request(f"{bridge_url.rstrip('/')}{path}", data=data, method=method, headers=headers)
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def list_notes(self) -> List[VaultNote]:
        if self.connection_mode == "plugin_api":
            response = self._http_request("/notes")
            notes: List[VaultNote] = []
            for item in response.get("notes", []):
                notes.append(
                    self._parse_note_content(
                        item["path"],
                        item.get("content", ""),
                        datetime.fromisoformat(item["modified_at"]),
                        datetime.fromisoformat(item["created_at"]) if item.get("created_at") else None,
                    )
                )
            return notes

        notes: List[VaultNote] = []
        for path in self._iter_files({".md", ".markdown"}):
            relative = path.relative_to(self._vault_root()).as_posix()
            stat = path.stat()
            text = path.read_text(encoding="utf-8", errors="ignore")
            notes.append(
                self._parse_note_content(
                    relative_path=relative,
                    text=text,
                    modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
                    created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
                )
            )
        return notes

    def read_note(self, path: str) -> VaultNote:
        if self.connection_mode == "plugin_api":
            item = self._http_request(f"/notes/{quote(path, safe='')}")
            return self._parse_note_content(
                item["path"],
                item.get("content", ""),
                datetime.fromisoformat(item["modified_at"]),
                datetime.fromisoformat(item["created_at"]) if item.get("created_at") else None,
            )

        full_path = (self._vault_root() / path).resolve()
        stat = full_path.stat()
        text = full_path.read_text(encoding="utf-8", errors="ignore")
        return self._parse_note_content(
            relative_path=path,
            text=text,
            modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
            created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
        )

    def write_note(self, path: str, content: str, frontmatter: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = content
        if frontmatter:
            payload = f"---\n{yaml.safe_dump(frontmatter, sort_keys=True).strip()}\n---\n{content}"

        if self.connection_mode == "plugin_api":
            return self._http_request("/notes", method="POST", payload={"path": path, "content": payload})

        if not self.connection_config.get("write_enabled"):
            raise ValueError("Knowledge vault export is disabled for this connection")

        full_path = (self._vault_root() / path).resolve()
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(payload, encoding="utf-8")
        return {"success": True, "path": path}

    def list_attachments(self) -> List[VaultAttachment]:
        if self.connection_mode == "plugin_api":
            response = self._http_request("/attachments")
            attachments: List[VaultAttachment] = []
            for item in response.get("attachments", []):
                content = self._http_request(f"/attachments/{quote(item['path'], safe='')}")
                attachments.append(
                    VaultAttachment(
                        path=item["path"],
                        filename=Path(item["path"]).name,
                        content_type=item.get("content_type") or mimetypes.guess_type(item["path"])[0] or "application/octet-stream",
                        data=content.get("data", "").encode("utf-8"),
                        modified_at=datetime.fromisoformat(item["modified_at"]),
                        created_at=datetime.fromisoformat(item["created_at"]) if item.get("created_at") else None,
                        cursor=item.get("cursor"),
                    )
                )
            return attachments

        attachments: List[VaultAttachment] = []
        for path in self._iter_files(None):
            if path.suffix.lower() in {".md", ".markdown"}:
                continue
            relative = path.relative_to(self._vault_root()).as_posix()
            stat = path.stat()
            data = path.read_bytes()
            modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
            attachments.append(
                VaultAttachment(
                    path=relative,
                    filename=path.name,
                    content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                    data=data,
                    modified_at=modified_at,
                    created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
                    cursor=self._cursor_for(relative, modified_at, data),
                )
            )
        return attachments

    def read_attachment(self, path: str) -> VaultAttachment:
        if self.connection_mode == "plugin_api":
            item = self._http_request(f"/attachments/{quote(path, safe='')}")
            data = item.get("data", "").encode("utf-8")
            modified_at = datetime.fromisoformat(item["modified_at"])
            return VaultAttachment(
                path=path,
                filename=Path(path).name,
                content_type=item.get("content_type") or mimetypes.guess_type(path)[0] or "application/octet-stream",
                data=data,
                modified_at=modified_at,
                created_at=datetime.fromisoformat(item["created_at"]) if item.get("created_at") else None,
                cursor=item.get("cursor") or self._cursor_for(path, modified_at, data),
            )

        full_path = (self._vault_root() / path).resolve()
        stat = full_path.stat()
        data = full_path.read_bytes()
        modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        return VaultAttachment(
            path=path,
            filename=full_path.name,
            content_type=mimetypes.guess_type(full_path.name)[0] or "application/octet-stream",
            data=data,
            modified_at=modified_at,
            created_at=datetime.fromtimestamp(stat.st_ctime, tz=timezone.utc),
            cursor=self._cursor_for(path, modified_at, data),
        )

    def get_health(self) -> Dict[str, Any]:
        if self.connection_mode == "plugin_api":
            try:
                response = self._http_request("/health")
                return {"status": response.get("status", "ok"), "details": response}
            except (OSError, ValueError, TimeoutError) as exc:
                return {"status": "error", "details": {"message": str(exc)}}

        try:
            root = self._vault_root()
            details: Dict[str, Any] = {
                "path": root.as_posix(),
                "exists": root.exists(),
                "mode": self.connection_mode,
            }
            if self.connection_mode == "git":
                details["git_metadata_present"] = (root / ".git").exists()
                details["branch"] = self.connection_config.get("branch") or "main"
            return {"status": "ok" if root.exists() else "error", "details": details}
        except (OSError, ValueError) as exc:
            return {"status": "error", "details": {"message": str(exc)}}

    def get_capabilities(self) -> Dict[str, Any]:
        return {
            "supports_notes": True,
            "supports_attachments": True,
            "supports_frontmatter": True,
            "supports_wikilinks": True,
            "supports_export": bool(self.connection_config.get("write_enabled")) or self.connection_mode == "plugin_api",
            "supports_connection_mode": self.connection_mode,
        }
