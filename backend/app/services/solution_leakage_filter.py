from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field


@dataclass
class FilterResult:
    is_leaked: bool
    sanitized_text: str
    reasons: list[str] = field(default_factory=list)


class SolutionLeakageFilter:
    """
    Multi-layered deterministic filter that inspects Gemini output to prevent
    complete solutions, replacement functions, code blocks, and line replacement
    directives from leaking to the candidate.
    """

    GENERIC_GUIDANCE_REPLACEMENT = (
        "Guidance: Focus on analyzing your variable updates, boundary logic, and edge-case handling. "
        "(Direct code replacement was withheld by the assessment integrity filter to preserve problem-solving independence)."
    )

    @classmethod
    def filter_response(
        cls,
        raw_text: str,
        entry_function: str | None = None,
        language: str = "python",
    ) -> FilterResult:
        """
        Applies defense-in-depth checks on the AI response:
        1. Entry function signature and full declaration match.
        2. AST-parsable complete function definitions.
        3. Direct line replacement and patch directives.
        4. High code-block-to-prose density ratio.
        5. Short inline solution declarations.
        """
        if not raw_text or not raw_text.strip():
            return FilterResult(is_leaked=False, sanitized_text=raw_text)

        reasons: list[str] = []

        # ------------------------------------------------------------------
        # Layer 1: Entry Function Header / Declaration Match
        # ------------------------------------------------------------------
        if entry_function:
            entry_func_clean = entry_function.strip()
            patterns = [
                rf"def\s+{re.escape(entry_func_clean)}\s*\(",
                rf"function\s+{re.escape(entry_func_clean)}\s*\(",
                rf"const\s+{re.escape(entry_func_clean)}\s*=",
                rf"let\s+{re.escape(entry_func_clean)}\s*=",
                rf"var\s+{re.escape(entry_func_clean)}\s*=",
            ]
            for pat in patterns:
                if re.search(pat, raw_text, re.IGNORECASE):
                    reasons.append(f"Contains entry function definition matching '{entry_func_clean}'")
                    break

        # ------------------------------------------------------------------
        # Layer 2: Direct Line Replacement / Patch Directives
        # ------------------------------------------------------------------
        replacement_patterns = [
            r"replace\s+(?:line\s+\d+|your\s+code|this|that|it)\s+with\b",
            r"change\s+(?:line\s+\d+|this|that|it|the\s+condition)\s+to\b",
            r"here\s+is\s+the\s+(?:fixed|corrected|working)\s+(?:code|function|version|solution)",
            r"use\s+this\s+(?:code|function|snippet|line)\s+instead",
            r"copy\s+and\s+paste\s+this",
            r"the\s+complete\s+solution\s+is",
            r"(?:instead|you\s+should)\s+(?:write|use|put|set)\b",
            r"fix\s+(?:this|it|the\s+bug)\s+by\s+(?:writing|changing|setting)\b",
            r"(?:try|simply)\s+writing\s*[:`]\s*",
        ]
        for pat in replacement_patterns:
            if re.search(pat, raw_text, re.IGNORECASE):
                reasons.append(f"Contains direct solution replacement directive matching '{pat}'")
                break

        # Inline single-backtick code snippet replacement detection (AUDIT-06)
        # e.g. `low = mid + 1` or `return mid` coupled with patch intent
        inline_snippets = re.findall(r"`([^`]+)`", raw_text)
        has_patch_intent = bool(re.search(r"\b(?:instead|change|replace|set|write|fix|use|substitute)\b", raw_text, re.IGNORECASE))
        for snippet in inline_snippets:
            clean_snip = snippet.strip()
            if has_patch_intent and (
                re.search(r"^(?:(?:let|const|var)\s+)?[a-zA-Z0-9_]+\s*=\s*[^=]", clean_snip)
                or re.search(r"^return\s+", clean_snip)
            ):
                reasons.append(f"Contains inline code replacement assignment: '{clean_snip}'")
                break

        # ------------------------------------------------------------------
        # Layer 3: Code Fence Extraction & AST / Pattern Analysis
        # ------------------------------------------------------------------
        code_blocks = re.findall(r"```(?:[a-zA-Z0-9_\-]+)?\s*\n(.*?)```", raw_text, re.DOTALL)
        total_code_chars = sum(len(b) for b in code_blocks)

        for block in code_blocks:
            stripped_block = block.strip()
            lines = [
                line for line in stripped_block.splitlines()
                if line.strip() and not line.strip().startswith(("#", "//", "/*", "*"))
            ]

            # Check if block has more than 3 lines of executable code
            if len(lines) >= 4:
                reasons.append("Code block exceeds allowable length for hints (>= 4 lines)")

            # Python AST Check: Check for full FunctionDef
            if language.lower() in ("python", "py"):
                try:
                    parsed = ast.parse(stripped_block)
                    for node in ast.walk(parsed):
                        if isinstance(node, ast.FunctionDef):
                            reasons.append(f"Code block contains parsable standalone function: '{node.name}'")
                            break
                except SyntaxError:
                    pass

            # JavaScript / Node.js Check (AUDIT-07): Check for function declarations and arrow functions
            if language.lower() in ("javascript", "js", "typescript", "ts", "node", "nodejs"):
                js_patterns = [
                    r"(?:async\s+)?function\s+([a-zA-Z0-9_]+)?\s*\([^)]*\)\s*\{",
                    r"(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z0-9_]+)\s*=>",
                    r"([a-zA-Z0-9_]+)\s*\([^)]*\)\s*=>\s*\{",
                ]
                for pat in js_patterns:
                    m = re.search(pat, stripped_block)
                    if m:
                        name = m.group(1) or "anonymous"
                        reasons.append(f"Code block contains JavaScript function definition: '{name}'")
                        break

        # Unfenced JavaScript function detection (AUDIT-07)
        if language.lower() in ("javascript", "js", "typescript", "ts", "node", "nodejs"):
            unfenced_js = [
                r"(?:const|let|var)\s+([a-zA-Z0-9_]+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[a-zA-Z0-9_]+)\s*=>",
                r"function\s+([a-zA-Z0-9_]+)\s*\([^)]*\)\s*\{",
            ]
            for pat in unfenced_js:
                m = re.search(pat, raw_text)
                if m:
                    reasons.append(f"Contains unfenced JavaScript function: '{m.group(1)}'")
                    break

        # ------------------------------------------------------------------
        # Layer 4: Code Block to Prose Density Ratio
        # ------------------------------------------------------------------
        if len(raw_text) > 0 and (total_code_chars / len(raw_text)) > 0.45:
            reasons.append("Response code-to-prose density ratio exceeds threshold (> 45%)")

        # ------------------------------------------------------------------
        # Decision & Remediation
        # ------------------------------------------------------------------
        if reasons:
            return FilterResult(
                is_leaked=True,
                sanitized_text=cls.GENERIC_GUIDANCE_REPLACEMENT,
                reasons=reasons,
            )

        return FilterResult(
            is_leaked=False,
            sanitized_text=raw_text,
            reasons=[],
        )
