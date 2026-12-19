from dataclasses import dataclass, field


@dataclass
class Track:
    source: str  # "spotify" or "youtube"
    id: str  # Spotify track ID or YouTube videoId
    title: str
    artists: list[str] = field(default_factory=list)
    duration: int | None = None  # seconds
    album: str = ""

    @property
    def url(self) -> str:
        if self.source == "spotify":
            return f"https://open.spotify.com/track/{self.id}"
        return f"https://music.youtube.com/watch?v={self.id}"

    @property
    def label(self) -> str:
        return f"{', '.join(self.artists)} - {self.title}" if self.artists else self.title

    @property
    def key(self) -> str:
        return f"{self.source}:{self.id}"
