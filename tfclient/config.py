import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    data: Path = Path("/data")
    bundle: str = "ph.telegra.Telegraph"
    app_id: str = "686449807"

    @property
    def session(self) -> Path:
        return self.data / "tf-session.json"

    @property
    def context(self) -> Path:
        return self.data / "store-context.json"

    @property
    def credential(self) -> Path:
        return self.data / "credential.bin"

    @property
    def work(self) -> Path:
        return self.data / "work"

    @property
    def out(self) -> Path:
        """Finished builds, one folder each."""
        return self.data / "out"

    @classmethod
    def from_env(cls, env=os.environ) -> "Config":
        return cls(data=Path(env.get("DATA_DIR") or "/data"))
