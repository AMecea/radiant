"""hooks step — find the lines of a recording worth opening a reel / short with.

A hook is a short passage (a sentence or two) put at the very start of a short
vertical video, ahead of the main clip, to stop people scrolling. This step reads the
word-level transcript the ``transcribe`` step writes (``<stem>.words.json``), asks a
language model for the best hooks — on a ``theme`` the editor names, or from
``material`` they give (slides, a PDF, notes) — and writes ``<stem>.hooks.json``, the
file textcut lists as "Hooks" when it sits next to the ``.words.json``.

It works the way ``recommend`` does: the model gets the transcript as numbered lines
and answers with line numbers, which the step turns back into word-exact times. A
hook is always the speaker's own words, never a sentence from the material.

The prompt exists twice: here (run unattended) and in textcut's
``src/core/recprompt.ts`` (``buildHookPrompt``, pasted into a chat by hand). Change
them together.
"""

import base64
import json
import re
import sys
from pathlib import Path

from . import recommend as rec
from .base import Output, Param, Step, StepContext

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".gif": "image/gif"}

# The answer's shape: `recommend`'s, with the list called "hooks".
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"hooks": rec.ANSWER_SCHEMA["properties"]["clips"]},
    "required": ["hooks"],
    "additionalProperties": False,
}


class HooksStep(Step):
    action = "hooks"
    summary = ("Find hooks — short lines to open a reel with — for a theme or from slides "
               "(writes <stem>.hooks.json).")
    params = (
        Param("words", "The <stem>.words.json written by `transcribe` with word_timestamps: true.",
              type="path", required=True),
        Param("theme", "What the hook should be about, in your own words. Without a theme or "
                       "material, the strongest opening lines of the recording are proposed."),
        Param("material", "A file the model reads first to learn what the message is about: "
                          "slides or notes as a PDF, an image, or text / Markdown. Several files "
                          "go in a list.", type="path"),
        Param("count", "How many hooks to propose.", type="int", default=8),
        Param("min_seconds", "Shortest hook worth proposing.", type="float", default=2),
        Param("max_seconds", "Longest hook worth proposing.", type="float", default=10),
        Param("language", "Language for the titles, tags and reasons "
                          "(default: the transcript's own language)."),
        Param("guidance", "Anything else the model should know when choosing: who the audience "
                          "is, what kind of hook works for you."),
        Param("model", "Claude model that picks the hooks (needs ANTHROPIC_API_KEY).",
              default=rec.DEFAULT_MODEL),
        Param("effort", "How hard the model thinks about it.", type="enum", default="high",
              choices=("low", "medium", "high", "xhigh", "max")),
        Param("command", "Instead of the Claude API, pipe the prompt to this shell command and "
                         "read its answer from stdout — e.g. 'claude -p' to use a logged-in "
                         "Claude Code. `model` and `effort` are then ignored. A PDF or image in "
                         "`material` is then named by its path in the prompt, so the command "
                         "must be able to open files (as 'claude -p' can)."),
        Param("pause", "A silence at least this long (seconds) ends a transcript line, so a "
                       "hook can start or end there.", type="float", default=0.6),
    )
    outputs = (
        Output("hooks", "Absolute path to the written <stem>.hooks.json.", artifact=True),
    )

    def run(self, params: dict, ctx: StepContext) -> dict:
        words_path = Path(self.require(params, "words"))
        stem = re.sub(r"\.words\.json$|\.json$", "", words_path.name, flags=re.I)
        out = ctx.out_path(stem + ".hooks.json")
        result = {"hooks": str(out.resolve())}
        count = int(params.get("count") or 8)
        command = params.get("command")
        model = params.get("model") or rec.DEFAULT_MODEL
        given = params.get("material") or []
        files = [Path(str(m)) for m in (given if isinstance(given, (list, tuple)) else [given])]

        if ctx.dry_run:
            who = f"`{command}`" if command else model
            using = f" using {', '.join(f.name for f in files)}" if files else ""
            print(f"  [dry-run] would ask {who} for {count} hooks from {words_path}{using} → {out}")
            return result
        if not words_path.exists():
            sys.exit(f"Error: word-level transcript not found: {words_path} "
                     "(run `transcribe` with word_timestamps: true)")
        for f in files:
            if not f.is_file():
                sys.exit(f"Error: material not found: {f}")

        data = json.loads(words_path.read_text(encoding="utf-8"))
        lines = rec.transcript_lines(data, pause=float(params.get("pause") or 0.6))
        if not lines:
            sys.exit(f"Error: {words_path} has no word timestamps "
                     "(run `transcribe` with word_timestamps: true)")

        material = read_material(files, attach=not command)
        prompt = build_prompt(
            lines, count=count,
            min_seconds=float(params.get("min_seconds") or 2),
            max_seconds=float(params.get("max_seconds") or 10),
            language=params.get("language") or data.get("language") or "the transcript's language",
            theme=params.get("theme"), guidance=params.get("guidance"),
            attached=bool(material["blocks"]), texts=material["texts"], paths=material["paths"],
        )
        using = f" (with {', '.join(f.name for f in files)})" if files else ""
        print(f"  {len(lines)} transcript lines, {lines[-1]['end'] / 60:.0f} min — asking "
              f"{'`' + command + '`' if command else model} for {count} hooks{using}...")
        answer = (rec.ask_command(command, prompt) if command
                  else rec.ask_claude(prompt, model=model, effort=params.get("effort") or "high",
                                      schema=ANSWER_SCHEMA, attachments=material["blocks"]))

        hooks = rec.place_clips(rec.parse_answer(answer, "hooks"), lines, noun="Hook")[:count]
        if not hooks:
            sys.exit("Error: the model proposed no usable hooks.")
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "hooks": hooks}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        for h in hooks:
            secs = sum(e - s for s, e in h["ranges"])
            print(f"    {h['score']:3d}  {rec.clock(h['ranges'][0][0]):>8}  {secs:4.0f}s  {h['title']}")
        print(f"  {len(hooks)} hooks written to {out}")
        return result


# -- the editor's material ------------------------------------------------------


def read_material(files: list[Path], *, attach: bool) -> dict:
    """Sort the material by how it reaches the model: text goes into the prompt
    (``texts``, as (name, text)); a PDF or an image is attached to the request as a
    content block (``blocks``) — or, when nothing can be attached (the `command`
    backend), named in the prompt by its path (``paths``)."""
    texts: list[tuple[str, str]] = []
    blocks: list[dict] = []
    paths: list[str] = []
    for f in files:
        ext = f.suffix.lower()
        if ext == ".pdf" or ext in IMAGE_TYPES:
            if not attach:
                paths.append(str(f.resolve()))
                continue
            data = base64.standard_b64encode(f.read_bytes()).decode("ascii")
            blocks.append({"type": "document" if ext == ".pdf" else "image",
                           "source": {"type": "base64", "data": data,
                                      "media_type": "application/pdf" if ext == ".pdf" else IMAGE_TYPES[ext]}})
            continue
        try:
            texts.append((f.name, f.read_text(encoding="utf-8").strip()))
        except UnicodeDecodeError:
            sys.exit(f"Error: can't read the material {f}: give a PDF, an image "
                     "(png, jpg, webp, gif) or a text / Markdown file.")
    return {"texts": texts, "blocks": blocks, "paths": paths}


# -- the prompt -----------------------------------------------------------------


def build_prompt(lines: list[dict], *, count: int, min_seconds: float, max_seconds: float,
                 language: str, theme: str | None = None, guidance: str | None = None,
                 attached: bool = False, texts: list[tuple[str, str]] | tuple = (),
                 paths: list[str] | tuple = ()) -> str:
    numbered = "\n".join(f"{i} [{rec.clock(l['start'])}] {l['text']}" for i, l in enumerate(lines, 1))
    theme = (theme or "").strip()
    has_material = bool(attached or texts or paths)
    about = f"\nThe editor wants hooks on this theme:\n{theme}\n" if theme else ""
    if has_material:
        if attached and not texts and not paths:
            where = "The editor attached material to this message (slides, a PDF, notes)."
        else:
            spots = ([("attached to this message")] if attached else []) \
                + (["in the <material> tags below"] if texts else []) \
                + (["in the files listed below, which you should open"] if paths else [])
            where = f"The editor gave you material (slides, a PDF, notes): {' and '.join(spots)}."
        about += (f"\n{where} Read it first: it shows what the message is about and which points "
                  "matter most. A hook is still a line of the transcript, in the speaker's own "
                  "words, never a sentence taken from the material.\n")
        if paths:
            about += "".join(f"- {p}\n" for p in paths)
    on_theme = (f"- It is on {'the theme' if theme else 'what the material is about'}: the line "
                "where the speaker says it most sharply, not one that only mentions it.\n"
                if theme or has_material else "")
    extra = f"\nWhat the editor asked for:\n{guidance.strip()}\n" if guidance and guidance.strip() else ""
    material = "".join(f'<material name="{name}">\n{text}\n</material>\n\n' for name, text in texts)
    return f"""\
You are finding hooks in a recording: short passages that an editor will put at the very \
start of a short vertical video (Instagram Reels, YouTube Shorts, TikTok), ahead of the main \
clip, to stop people scrolling. The editor will listen to the first few on your list and use \
one, so a hook that only makes sense with the sentences around it costs them time.

Below is the full transcript, one numbered line per phrase, each with the time it starts. \
It was transcribed automatically, so expect misheard words and missing punctuation.
{about}
Propose the {count} best hooks, each between {min_seconds:.0f} and {max_seconds:.0f} seconds \
long (a line's length is the gap to the next line's start time). A hook is usually one line, \
sometimes two or three in a row.

What makes a hook work:
{on_theme}- It makes the viewer need what comes next: a question, a bold or surprising claim, a \
tension, the first line of a story.
- It is whole as spoken: it starts where a sentence starts and ends where the speaker's voice \
lands, never in the middle of a thought.
- It stands alone. Someone who has never heard the speaker gets it with no context: no \
"as I said", no pronoun whose referent was left behind.
- It is the speaker at their most direct and alive, not a reading, a list or an explanation.
- Prefer variety: different angles, from different parts of the recording; do not overlap hooks.

Announcements, greetings, prayers read out and housekeeping are not hooks. If the recording \
has fewer than {count} lines that would really work, return fewer.
{extra}
For each hook give:
- "title": a few words that name it, in {language} — the editor scans these to pick one.
- "score": 0-100, how well it would open a short. Be discriminating: reserve 90+ for hooks \
you would use as they are, and let weaker ones score lower.
- "why": one sentence, in {language}, on why it would stop the scroll and anything the editor \
should check.
- "tags": one to three short labels in {language} for the kind of hook (question, claim, \
story, promise, ...).
- "parts": the line numbers it covers, as {{"from": first line, "to": last line}}, inclusive. \
For a single line, the same number twice.

Answer with one JSON object and nothing else, in this shape:
{{"hooks": [{{"title": "...", "score": 90, "why": "...", "tags": ["..."], \
"parts": [{{"from": 12, "to": 12}}]}}]}}

{material}<transcript>
{numbered}
</transcript>"""
