"""Deterministic Markdown renderer for browser accessibility snapshots.

This is intentionally small and dependency-free. It is used by Camofox-backed
web extraction, not by browser tools, so the default output strips actionable
refs and controls.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Optional


_ROLE_RE = re.compile(
    r"^\s*(?:-\s*)?['\"]?(?P<role>[A-Za-z][\w-]*)['\"]?"
    r"(?P<rest>.*)$"
)
_QUOTED_NAME_RE = re.compile(r'"((?:[^"\\]|\\.)*)"')
_REF_RE = re.compile(r"\[(?:ref=)?(?P<ref>e\d+)\]|@(?P<atref>e\d+)")
_LEVEL_RE = re.compile(r"\[level=(?P<level>\d+)\]")
_URL_RE = re.compile(r"^\s*(?:-\s*)?/url:\s*(?P<url>.+?)\s*$")
_COLON_TEXT_RE = re.compile(r"^\s*(?:\[[^\]]+\]\s*)*:\s*(?P<text>.+?)\s*$")

_CONTROL_ROLES = {
    "button",
    "textbox",
    "searchbox",
    "combobox",
    "checkbox",
    "radio",
    "switch",
    "slider",
    "spinbutton",
    "menuitem",
    "menuitemcheckbox",
    "menuitemradio",
    "option",
    "tab",
}
_CONTAINER_ROLES = {
    "root",
    "document",
    "main",
    "article",
    "section",
    "group",
    "region",
    "generic",
    "list",
    "rowgroup",
}
_SKIP_SUBTREE_ROLES = {
    "navigation",
    "banner",
    "contentinfo",
    "complementary",
    "search",
    "toolbar",
    "menu",
    "menubar",
}
_INLINE_ROLES = {
    "text",
    "strong",
    "emphasis",
    "term",
    "definition",
    "caption",
    "meter",
    "generic",
    "cell",
    "columnheader",
}
_IMAGE_ROLES = {"img", "image"}


@dataclass
class _Item:
    role: str
    text: str
    ref: str = ""
    level: int = 0
    url: str = ""
    indent: int = 0
    children: list["_Item"] = field(default_factory=list)


def render_accessibility_markdown(
    snapshot_text: str,
    *,
    url: str = "",
    title: str = "",
    emit_refs: bool = False,
    emit_controls: bool = False,
) -> str:
    """Render accessibility snapshot text to stable Markdown.

    The caller owns the source contract. Camofox extraction passes accessibility
    snapshots here; other web backends do not route through this renderer.
    """
    if not isinstance(snapshot_text, str):
        return ""

    text = snapshot_text.strip()
    if not text:
        return ""

    root = _parse_tree(text)
    content_nodes = _select_content_nodes(root)
    blocks = _render_nodes(content_nodes, emit_refs=emit_refs, emit_controls=emit_controls)
    output = _join_blocks(blocks)
    if not output and title:
        output = f"# {title.strip()}"
    return output


def _parse_tree(text: str) -> _Item:
    root = _Item(role="root", text="", indent=-1)
    stack: list[_Item] = [root]

    for line in text.splitlines():
        if not line.strip():
            continue
        node = _parse_line(line)
        if node is None:
            continue
        while stack and node.indent <= stack[-1].indent:
            stack.pop()
        stack[-1].children.append(node)
        stack.append(node)

    return root


def _parse_line(line: str) -> Optional[_Item]:
    indent = len(line) - len(line.lstrip(" "))
    url_match = _URL_RE.match(line)
    if url_match:
        return _Item(role="/url", text="", url=_clean_url(url_match.group("url")), indent=indent)

    parsed = _parse_role_line(line)
    if parsed:
        parsed.indent = indent
    return parsed


def _parse_role_line(line: str) -> Optional[_Item]:
    match = _ROLE_RE.match(line)
    if not match:
        return None

    role = match.group("role").lower()
    rest = match.group("rest") or ""
    if role == "url":
        return None

    quoted = _QUOTED_NAME_RE.search(rest)
    if quoted:
        raw_name = quoted.group(1)
        if "\\" in raw_name:
            try:
                name = ast.literal_eval(f'"{raw_name}"')
            except (SyntaxError, ValueError):
                name = raw_name
        else:
            name = raw_name
    else:
        colon = _COLON_TEXT_RE.search(rest)
        name = colon.group("text") if colon else ""

    if not name and role not in _CONTAINER_ROLES:
        # Last-resort: remove metadata/ref fragments and keep useful prose.
        name = re.sub(r"\[[^\]]+\]", "", rest).strip(" :-'")

    ref_match = _REF_RE.search(rest)
    ref = ""
    if ref_match:
        ref = ref_match.group("ref") or ref_match.group("atref") or ""

    level_match = _LEVEL_RE.search(rest)
    level = 0
    if level_match:
        try:
            level = max(1, min(6, int(level_match.group("level"))))
        except ValueError:
            level = 0

    return _Item(role=role, text=_strip_refs(name).strip(), ref=ref, level=level)


def _select_content_nodes(root: _Item) -> list[_Item]:
    mains = _find_nodes(root, "main")
    if mains:
        return mains
    articles = _find_nodes(root, "article")
    if articles:
        return articles
    return root.children


def _find_nodes(node: _Item, role: str) -> list[_Item]:
    found: list[_Item] = []
    if node.role == role:
        found.append(node)
    for child in node.children:
        found.extend(_find_nodes(child, role))
    return found


def _render_nodes(nodes: list[_Item], *, emit_refs: bool, emit_controls: bool) -> list[str]:
    blocks: list[str] = []
    for node in nodes:
        blocks.extend(_render_node(node, emit_refs=emit_refs, emit_controls=emit_controls))
    return blocks


def _render_node(node: _Item, *, emit_refs: bool, emit_controls: bool) -> list[str]:
    role = node.role

    if role == "list":
        rendered_items = []
        for child in node.children:
            if child.role == "listitem":
                text = _inline_text(child.children, emit_refs=emit_refs) or _clean_inline(child.text)
                if text:
                    rendered_items.append(f"- {text}")
            else:
                rendered_items.extend(_render_node(child, emit_refs=emit_refs, emit_controls=emit_controls))
        return ["\n".join(rendered_items)] if rendered_items else []

    if role in _IMAGE_ROLES:
        text = _clean_inline(node.text)
        return [text] if text else []

    if role == "/url" or role in _SKIP_SUBTREE_ROLES:
        return []

    if role in _CONTROL_ROLES:
        if not emit_controls:
            return []
        return [_render_control(node, emit_refs=emit_refs)]

    if role == "heading":
        text = _heading_text(node)
        if not text:
            return []
        ref = f" [{node.ref}]" if emit_refs and node.ref else ""
        return [f"{'#' * (node.level or 2)} {text}{ref}"]

    if role == "paragraph":
        text = _inline_text(node.children, emit_refs=emit_refs) or _clean_inline(node.text)
        return [text] if text else []

    if role == "link":
        rendered = _render_link(node, emit_refs=emit_refs)
        return [rendered] if rendered else []

    if role in {"code", "pre"}:
        code = _plain_text(node).strip()
        if not code:
            return []
        return [f"```\n{code}\n```"]

    if role == "table":
        table = _render_table(node, emit_refs=emit_refs)
        return [table] if table else []

    if role == "listitem":
        text = _inline_text(node.children, emit_refs=emit_refs) or _clean_inline(node.text)
        return [f"- {text}"] if text else []

    if role == "row":
        row = _render_row(node, emit_refs=emit_refs)
        return [row] if row else []

    if role in _CONTAINER_ROLES:
        # Containers are structural; their accessible names are usually UI chrome.
        return _render_nodes(node.children, emit_refs=emit_refs, emit_controls=emit_controls)

    if role == "application":
        blocks = [_clean_inline(node.text)] if node.text else []
        blocks.extend(_render_nodes(node.children, emit_refs=emit_refs, emit_controls=emit_controls))
        return [block for block in blocks if block]

    if role in _INLINE_ROLES:
        text = _inline_text(node.children, emit_refs=emit_refs) if node.children else _clean_inline(node.text)
        return [text] if text else []

    if node.children:
        return _render_nodes(node.children, emit_refs=emit_refs, emit_controls=emit_controls)

    text = _clean_inline(node.text)
    return [text] if text else []


def _heading_text(node: _Item) -> str:
    non_anchor_children = [child for child in node.children if not _is_direct_anchor_link(child)]
    child_text = _inline_text(non_anchor_children)
    text = child_text or node.text
    text = re.sub(r"\s*Direct link to\s+.*$", "", text).strip()
    text = _clean_inline(text)
    return text


def _render_link(node: _Item, *, emit_refs: bool) -> str:
    url = _node_url(node)
    text = _link_text(node)
    if not text or _should_skip_link(text, url, emit_refs=emit_refs):
        return ""
    if url:
        ref = f" [{node.ref}]" if emit_refs and node.ref else ""
        return f"[{text}]({url}){ref}"
    ref = f" [{node.ref}]" if emit_refs and node.ref else ""
    return f"{text}{ref}"


def _render_control(node: _Item, *, emit_refs: bool) -> str:
    text = _clean_inline(node.text)
    if not text:
        return ""
    ref = f" [{node.ref}]" if emit_refs and node.ref else ""
    return f"<{node.role} \"{text}\"{ref}>"


def _render_table(node: _Item, *, emit_refs: bool) -> str:
    rows = _find_nodes(node, "row")
    lines: list[str] = []
    for row in rows:
        rendered = _render_table_row(row, emit_refs=emit_refs)
        if rendered:
            lines.append(rendered)
    return "\n".join(lines)


def _render_table_row(row: _Item, *, emit_refs: bool) -> str:
    cells = [child for child in row.children if child.role in {"cell", "columnheader"}]
    if cells and all(cell.role == "columnheader" for cell in cells):
        return ""

    if len(cells) >= 2:
        first = _inline_text([cells[0]])
        rest = _clean_inline(" — ".join(filter(None, (_inline_text([cell]) for cell in cells[1:]))))
        if first and rest:
            return f"- {first}: {rest}"
        if first:
            return f"- {first}"

    text = _inline_text(row.children) or _clean_inline(row.text)
    return f"- {text}" if text else ""


def _render_row(node: _Item, *, emit_refs: bool) -> str:
    return _render_table_row(node, emit_refs=emit_refs)


def _inline_text(nodes: list[_Item], *, emit_refs: bool = False) -> str:
    fragments: list[str] = []
    for node in nodes:
        fragment = _inline_fragment(node, emit_refs=emit_refs)
        if fragment:
            fragments.append(fragment)
    return _join_fragments(fragments)


def _inline_fragment(node: _Item, *, emit_refs: bool = False) -> str:
    role = node.role
    if role == "/url" or role in _CONTROL_ROLES or role in _SKIP_SUBTREE_ROLES:
        return ""
    if role in _IMAGE_ROLES:
        return _clean_inline(node.text)
    if role == "link":
        return _render_link(node, emit_refs=emit_refs)
    if role in {"code", "pre"}:
        text = _plain_text(node).strip()
        return f"`{text}`" if text else ""
    if role in _INLINE_ROLES or role in _CONTAINER_ROLES or role == "application":
        child_text = _inline_text(node.children, emit_refs=emit_refs) if node.children else ""
        text = child_text or node.text
        return _clean_inline(text)
    if node.children:
        return _inline_text(node.children, emit_refs=emit_refs)
    return _clean_inline(node.text)


def _plain_text(node: _Item) -> str:
    fragments: list[str] = []
    if node.text and node.role not in _CONTROL_ROLES and node.role not in _IMAGE_ROLES and node.role != "/url":
        fragments.append(_clean_inline(node.text))
    for child in node.children:
        if child.role in _CONTROL_ROLES or child.role in _IMAGE_ROLES or child.role == "/url":
            continue
        text = _plain_text(child)
        if text:
            fragments.append(text)
    return "\n".join(fragments)


def _link_text(node: _Item) -> str:
    child_text = _inline_text([child for child in node.children if child.role != "/url"])
    text = child_text or node.text
    text = re.sub(r"\s*\(opens in new tab\)\s*", "", text)
    return _clean_inline(text)


def _node_url(node: _Item) -> str:
    for child in node.children:
        if child.role == "/url" and child.url:
            return child.url
    return node.url


def _is_direct_anchor_link(node: _Item) -> bool:
    if node.role != "link":
        return False
    text = _clean_inline(node.text)
    url = _node_url(node)
    return text.startswith("Direct link to ") and url.startswith("#")


def _should_skip_link(text: str, url: str, *, emit_refs: bool = False) -> bool:
    if _is_skip_link_text(text) and url.startswith("#"):
        return True
    if text.startswith("Direct link to ") and url.startswith("#"):
        return True
    if _is_javascript_href(url) and not emit_refs:
        return True
    return False


def _is_skip_link_text(text: str) -> bool:
    return text.lower().startswith("skip to ")


def _is_javascript_href(url: str) -> bool:
    return _clean_url(url).casefold().startswith("javascript:")


def _join_fragments(fragments: list[str]) -> str:
    cleaned: list[str] = []
    for fragment in fragments:
        fragment = _clean_inline(fragment)
        if not fragment:
            continue
        cleaned.append(fragment)
    return _clean_inline(" ".join(cleaned))


def _join_blocks(blocks: list[str]) -> str:
    cleaned = [block.strip() for block in blocks if block and block.strip()]
    cleaned = _drop_preamble_before_primary_heading(cleaned)
    output = "\n\n".join(cleaned).strip()
    output = re.sub(r"\n{3,}", "\n\n", output)
    return output


def _drop_preamble_before_primary_heading(blocks: list[str]) -> list[str]:
    for idx, block in enumerate(blocks):
        if block.startswith("# "):
            return blocks[idx:]
    return blocks


def _clean_inline(text: str) -> str:
    text = _strip_refs(str(text or ""))
    text = text.replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if _is_private_use_symbol_junk(text):
        return ""
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = text.replace(") .", ").")
    text = text.replace("] .", "].")
    text = text.replace("` .", "`.")
    return text.strip()


def _is_private_use_symbol_junk(text: str) -> bool:
    compact = "".join(ch for ch in (text or "") if not ch.isspace())
    if not compact:
        return False
    return all(
        "\ue000" <= ch <= "\uf8ff"
        or "\U000f0000" <= ch <= "\U000ffffd"
        or "\U00100000" <= ch <= "\U0010fffd"
        for ch in compact
    )


def _clean_url(url: str) -> str:
    url = str(url or "").strip()
    if (url.startswith('"') and url.endswith('"')) or (url.startswith("'") and url.endswith("'")):
        url = url[1:-1]
    return url.strip()


def _strip_refs(text: str) -> str:
    return _REF_RE.sub("", text).strip()
