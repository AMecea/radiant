"""Action registry: maps a plan's ``action:`` name to its Step implementation."""

from .base import Output, Param, Step, StepContext
from .braw_decode import BrawDecodeStep
from .clip import ClipStep
from .concat import ConcatStep
from .encode import EncodeStep
from .ffmpeg import FfmpegStep
from .hooks import HooksStep
from .pause import PauseStep
from .pipe import PipeStep
from .recommend import RecommendStep
from .shell import ShellStep
from .sync import SyncStep
from .transcribe import TranscribeStep
from .trim import TrimStep
from .upload import UploadStep
from .upload_stream import UploadStreamStep
from .youtube import YouTubeUploadStep

_STEP_CLASSES = [
    SyncStep, EncodeStep, ClipStep, TranscribeStep, UploadStep,
    PauseStep, FfmpegStep, BrawDecodeStep, PipeStep, ShellStep, UploadStreamStep,
    TrimStep, YouTubeUploadStep, ConcatStep, RecommendStep, HooksStep,
]

REGISTRY: dict[str, type[Step]] = {cls.action: cls for cls in _STEP_CLASSES}


def get_step(action: str) -> Step:
    if action not in REGISTRY:
        known = ", ".join(sorted(REGISTRY))
        raise KeyError(f"unknown action '{action}' (known actions: {known})")
    return REGISTRY[action]()


def produces_for(action: str) -> tuple[str, ...]:
    """Output keys an action declares (for plan reference validation)."""
    return REGISTRY[action].produced_keys() if action in REGISTRY else ()


def artifacts_for(action: str) -> tuple[str, ...]:
    """Output keys that are filesystem paths (for staleness detection)."""
    return REGISTRY[action].artifact_keys() if action in REGISTRY else ()


def required_params_for(action: str) -> tuple[str, ...]:
    """Names of params an action requires (for static plan validation)."""
    return REGISTRY[action].required_params() if action in REGISTRY else ()


def preview_safe(action: str) -> bool:
    """True when ``--preview`` cannot change the action's outputs, so they are
    worth recording even from a preview run."""
    return not REGISTRY[action].preview_affects_output if action in REGISTRY else False


__all__ = [
    "Step", "StepContext", "Param", "Output", "REGISTRY", "get_step",
    "produces_for", "artifacts_for", "required_params_for", "preview_safe",
]
