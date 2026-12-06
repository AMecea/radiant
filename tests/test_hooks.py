"""The hooks step: transcript (+ a theme, + material) → a model's line-numbered answer →
a `.hooks.json` with word-exact times. The model itself is never called here: the
`command` backend is pointed at a shell command that prints a canned answer, and the
Claude API call is replaced by a stand-in.
"""

import base64
import json
import shlex

import pytest

from radiant.steps import REGISTRY
from radiant.steps import recommend as rec
from radiant.steps.base import StepContext
from radiant.steps.hooks import HooksStep, build_prompt, read_material


def transcript(*words):
    return {"language": "ro", "duration": words[-1][1],
            "segments": [{"words": [{"start": s, "end": e, "word": w}]} for s, e, w in words]}


#   line 1: "Why hasn't he come?"      0.0 – 2.0
#   line 2: "Think about it"           2.2 – 3.4   (then a 2 s pause)
#   line 3: "Because he is patient."   5.4 – 7.6
SAMPLE = transcript(
    (0.0, 0.4, "Why"), (0.5, 0.9, "hasn't"), (1.0, 1.3, "he"), (1.4, 2.0, "come?"),
    (2.2, 2.6, "Think"), (2.7, 3.0, "about"), (3.1, 3.4, "it"),
    (5.4, 5.9, "Because"), (6.0, 6.2, "he"), (6.3, 6.5, "is"), (6.6, 7.6, "patient."),
)
LINES = rec.transcript_lines(SAMPLE)
ASK = dict(count=5, min_seconds=2, max_seconds=10, language="Romanian")
HOOK = {"title": "De ce n-a venit?", "score": 93, "why": "O întrebare.", "tags": ["întrebare"],
        "parts": [{"from": 1, "to": 1}]}


@pytest.fixture
def ctx(tmp_path):
    return StepContext(step_id="hooks", workdir=tmp_path)


@pytest.fixture
def words_file(tmp_path):
    p = tmp_path / "talk.words.json"
    p.write_text(json.dumps(SAMPLE))
    return p


def answering(tmp_path, answer) -> str:
    """A shell command that keeps the prompt and prints `answer`."""
    f = tmp_path / "answer.txt"
    f.write_text(answer if isinstance(answer, str) else json.dumps(answer))
    return f"cat > {shlex.quote(str(tmp_path / 'prompt.txt'))}; cat {shlex.quote(str(f))}"


class TestPrompt:
    def test_it_asks_for_short_hooks_from_the_numbered_transcript(self):
        p = build_prompt(LINES, **ASK)
        assert "1 [0:00] Why hasn't he come?" in p
        assert "the 5 best hooks, each between 2 and 10 seconds" in p
        assert "a few words that name it, in Romanian" in p
        assert '{"hooks": [{"title"' in p
        # nothing to be about: no theme line, no material
        assert "theme" not in p and "material" not in p

    def test_a_theme_is_what_the_hooks_are_about(self):
        p = build_prompt(LINES, **ASK, theme="  God's patience is not delay ", guidance="For Instagram.")
        assert "The editor wants hooks on this theme:\nGod's patience is not delay\n" in p
        assert "- It is on the theme: the line where the speaker says it most sharply" in p
        assert "What the editor asked for:\nFor Instagram.\n" in p

    def test_material_is_read_first_but_hooks_stay_the_speakers_words(self):
        attached = build_prompt(LINES, **ASK, attached=True)
        assert "The editor attached material to this message (slides, a PDF, notes). Read it first" in attached
        assert "never a sentence taken from the material" in attached
        assert "- It is on what the material is about" in attached

        inline = build_prompt(LINES, **ASK, texts=[("notes.md", "Point 1: patience")])
        assert "in the <material> tags below" in inline
        assert '<material name="notes.md">\nPoint 1: patience\n</material>\n\n<transcript>' in inline

        named = build_prompt(LINES, **ASK, paths=["/tmp/slides.pdf"])
        assert "in the files listed below, which you should open" in named
        assert "\n- /tmp/slides.pdf\n" in named


class TestMaterial:
    def test_text_goes_into_the_prompt_and_a_pdf_is_attached(self, tmp_path):
        notes = tmp_path / "notes.md"
        notes.write_text("Ideea: răbdare\n")
        pdf = tmp_path / "slides.PDF"
        pdf.write_bytes(b"%PDF-1.4 fake")
        png = tmp_path / "slide.png"
        png.write_bytes(b"\x89PNG fake")

        m = read_material([notes, pdf, png], attach=True)
        assert m["texts"] == [("notes.md", "Ideea: răbdare")] and m["paths"] == []
        assert m["blocks"] == [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.standard_b64encode(b"%PDF-1.4 fake").decode()}},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.standard_b64encode(b"\x89PNG fake").decode()}},
        ]

    def test_a_command_is_given_the_path_of_what_cant_be_piped(self, tmp_path):
        pdf = tmp_path / "slides.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        m = read_material([pdf], attach=False)
        assert m == {"texts": [], "blocks": [], "paths": [str(pdf.resolve())]}

    def test_a_file_that_is_neither_is_refused(self, tmp_path):
        odd = tmp_path / "deck.key"
        odd.write_bytes(b"\xff\xfe\x00binary")
        with pytest.raises(SystemExit, match="give a PDF, an image"):
            read_material([odd], attach=True)


class TestStep:
    def test_it_is_registered(self):
        assert REGISTRY["hooks"] is HooksStep
        assert HooksStep.required_params() == ("words",)
        assert HooksStep.artifact_keys() == ("hooks",)

    def test_it_writes_the_hooks_file_textcut_reads(self, ctx, words_file, tmp_path):
        slides = tmp_path / "slides.pdf"
        slides.write_bytes(b"%PDF-1.4 fake")
        cmd = answering(tmp_path, {"hooks": [
            {"title": "Weaker", "score": 60, "why": "", "tags": [], "parts": [{"from": 3, "to": 3}]},
            HOOK,
        ]})
        out = HooksStep().run({"words": str(words_file), "command": cmd, "count": 1,
                               "theme": "Răbdarea lui Dumnezeu", "material": str(slides)}, ctx)

        path = ctx.step_dir / "talk.hooks.json"
        assert out == {"hooks": str(path.resolve())}
        # best first, capped by `count`, in the words' own times
        assert json.loads(path.read_text()) == {"v": 1, "hooks": [
            {"title": "De ce n-a venit?", "score": 93, "tags": ["întrebare"], "why": "O întrebare.",
             "ranges": [[0.0, 2.0]]},
        ]}
        prompt = (tmp_path / "prompt.txt").read_text()
        assert "hooks on this theme:\nRăbdarea lui Dumnezeu\n" in prompt
        assert f"- {slides.resolve()}\n" in prompt  # a command can't be handed the PDF itself

    def test_the_claude_api_gets_the_pdf_attached(self, ctx, words_file, tmp_path, monkeypatch):
        slides = tmp_path / "slides.pdf"
        slides.write_bytes(b"%PDF-1.4 fake")
        asked = {}

        def fake(prompt, *, model, effort, schema, attachments):
            asked.update(model=model, effort=effort, prompt=prompt, schema=schema, attachments=attachments)
            return json.dumps({"hooks": [HOOK]})

        monkeypatch.setattr(rec, "ask_claude", fake)
        HooksStep().run({"words": str(words_file), "material": [str(slides)], "effort": "low"}, ctx)

        assert asked["model"] == "claude-opus-5-5" and asked["effort"] == "low"
        assert asked["schema"]["required"] == ["hooks"]
        assert [b["type"] for b in asked["attachments"]] == ["document"]
        assert "attached material to this message" in asked["prompt"]
        assert "in ro" in asked["prompt"]  # the transcript's own language
        assert json.loads((ctx.step_dir / "talk.hooks.json").read_text())["hooks"][0]["ranges"] == [[0.0, 2.0]]

    def test_an_answer_that_kept_the_word_clips_is_still_read(self, ctx, words_file, tmp_path):
        cmd = answering(tmp_path, {"clips": [{"score": 80, "parts": [{"from": 3, "to": 3}]}]})
        HooksStep().run({"words": str(words_file), "command": cmd}, ctx)
        hooks = json.loads((ctx.step_dir / "talk.hooks.json").read_text())["hooks"]
        assert hooks == [{"title": "Hook 1", "score": 80, "tags": [], "why": "", "ranges": [[5.4, 7.6]]}]

    def test_dry_run_asks_nobody(self, tmp_path, words_file, capsys):
        dry = StepContext(step_id="hooks", workdir=tmp_path, dry_run=True)
        out = HooksStep().run({"words": str(words_file), "command": "exit 1", "material": "slides.pdf"}, dry)
        assert out["hooks"].endswith("talk.hooks.json")
        assert "would ask `exit 1` for 8 hooks" in capsys.readouterr().out
        assert not (dry.step_dir / "talk.hooks.json").exists()

    def test_failures_stop_the_step_with_a_reason(self, ctx, words_file, tmp_path):
        with pytest.raises(SystemExit, match="word-level transcript not found"):
            HooksStep().run({"words": str(tmp_path / "missing.words.json"), "command": "true"}, ctx)
        with pytest.raises(SystemExit, match="material not found"):
            HooksStep().run({"words": str(words_file), "command": "true", "material": str(tmp_path / "no.pdf")}, ctx)
        nothing = answering(tmp_path, {"hooks": [{"title": "T", "parts": [{"from": 50, "to": 60}]}]})
        with pytest.raises(SystemExit, match="no usable hooks"):
            HooksStep().run({"words": str(words_file), "command": nothing}, ctx)


class TestTheClaudeRequest:
    def test_attachments_go_ahead_of_the_prompt(self, monkeypatch):
        """`ask_claude` sends a PDF as a content block before the text, and the hooks schema."""
        import anthropic

        sent = {}

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                from types import SimpleNamespace as NS
                return NS(stop_reason="end_turn", model="m", usage=NS(input_tokens=1, output_tokens=1),
                          content=[NS(type="text", text='{"hooks": []}')])

        class Client:
            def __init__(self, *a, **k):
                self.beta = self
                self.messages = self

            def stream(self, **kwargs):
                sent.update(kwargs)
                return Stream()

        monkeypatch.setattr(anthropic, "Anthropic", Client)
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": "AA=="}}
        assert rec.ask_claude("the prompt", model="m", effort="low", schema={"type": "object"},
                              attachments=[block]) == '{"hooks": []}'
        assert sent["messages"] == [{"role": "user", "content": [block, {"type": "text", "text": "the prompt"}]}]
        assert sent["output_config"]["format"] == {"type": "json_schema", "schema": {"type": "object"}}
        # without attachments the prompt goes as plain text, as `recommend` sends it
        rec.ask_claude("just text", model="m", effort="low")
        assert sent["messages"] == [{"role": "user", "content": "just text"}]
