import json
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict


@dataclass
class Lesson:
    number: int
    time: str = ""
    teacher: str = ""
    subject: str = ""


@dataclass
class DaySchedule:
    day_name: str
    lessons: Dict[int, Lesson] = field(default_factory=dict)


@dataclass
class ClassSchedule:
    class_name: str
    days: Dict[str, DaySchedule] = field(default_factory=dict)

    def to_dict(self):
        return {
            "class_name": self.class_name,
            "days": {
                name: {
                    "day_name": d.day_name,
                    "lessons": {str(k): asdict(v) for k, v in d.lessons.items()}
                }
                for name, d in self.days.items()
            }
        }

    @classmethod
    def from_dict(cls, data):
        days = {}
        for name, d in data.get("days", {}).items():
            lessons = {int(k): Lesson(**v) for k, v in d["lessons"].items()}
            days[name] = DaySchedule(d["day_name"], lessons)
        return cls(data["class_name"], days)

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: Path):
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))