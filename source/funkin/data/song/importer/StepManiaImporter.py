"""StepMania .sm/.ssc parsing and migration ported from StepManiaImporter.hx."""

from __future__ import annotations

from funkin.data.song.SongData import (
    SongChartData,
    SongCharacterData,
    SongMetadata,
    SongNoteData,
    SongTimeChange,
)
from funkin.data.song.importer.StepManiaData import (
    StepDifficulty,
    StepManiaChartType,
    StepManiaData,
    StepManiaMetadata,
    StepManiaNoteType,
    StepNote,
    StepStop,
    StepTimingPoint,
)
from funkin.util.Constants import DEFAULT_SCROLL_SPEED


class StepManiaImporter:
    def __init__(self) -> None:
        self._diff_metadata: dict[str, str] = {}

    @staticmethod
    def _chart_type(value: str) -> StepManiaChartType:
        if value == "dance-single":
            return StepManiaChartType.DANCE_SINGLE
        if value == "dance-double":
            return StepManiaChartType.DANCE_DOUBLE
        return StepManiaChartType.UNKNOWN

    @staticmethod
    def _parse_float(value: str, label: str) -> float:
        try:
            return float(value)
        except ValueError as error:
            raise ValueError("invalid {}: {!r}".format(label, value)) from error

    @staticmethod
    def _parse_int(value: str, label: str) -> int:
        try:
            return int(value)
        except ValueError as error:
            raise ValueError("invalid {}: {!r}".format(label, value)) from error

    def _parse_metadata_line(
        self, line: str, metadata: StepManiaMetadata
    ) -> None:
        parts = line.split(":")
        if len(parts) != 2:
            return
        key, value = (part.strip() for part in parts)
        if value.endswith(";"):
            value = value[:-1]

        attribute = {
            "TITLE": "title",
            "ARTIST": "artist",
            "GENRE": "genre",
            "BANNER": "banner",
            "BACKGROUND": "background",
        }.get(key)
        if attribute is not None:
            setattr(metadata, attribute, value)
        elif key == "CREDIT":
            if not metadata.credit:
                metadata.credit = value
            else:
                self._diff_metadata[key] = value
        elif key in ("STEPSTYPE", "DESCRIPTION", "DIFFICULTY"):
            self._diff_metadata[key] = value
        elif key == "OFFSET":
            metadata.offset = self._parse_float(value, "OFFSET")
        elif key == "SAMPLESTART":
            metadata.sample_start = self._parse_float(value, "SAMPLESTART")

    def _parse_timing_points(self, line: str) -> list[StepTimingPoint]:
        if line.startswith("#BPMS:"):
            line = line[6:]
        result = []
        for item in line.split(","):
            pair = item.split("=")
            if len(pair) != 2:
                continue
            beat = self._parse_float(pair[0].strip(), "BPM beat")
            bpm_value = pair[1].removesuffix(";").strip()
            result.append(
                StepTimingPoint(
                    self._parse_float(bpm_value, "BPM value"),
                    beat,
                )
            )
        return result

    def _parse_stops(self, line: str) -> list[StepStop]:
        if line.startswith("#STOPS:"):
            line = line[7:]
        result = []
        for item in line.split(","):
            pair = item.split("=")
            if len(pair) != 2:
                continue
            beat = self._parse_float(pair[0].strip(), "stop beat")
            duration = self._parse_float(
                pair[1].removesuffix(";").strip(), "stop duration"
            )
            result.append(StepStop(beat, duration))
        return result

    @staticmethod
    def _parse_measure(lines: list[str], measure_index: int) -> list[StepNote]:
        if not lines:
            return []
        row_size = 192.0 / len(lines)
        result = []
        for row_index, line in enumerate(lines):
            beat = (measure_index * 192 + row_size * row_index) / 48.0
            for column, symbol in enumerate(line):
                if symbol != "0":
                    result.append(StepNote.from_symbol(symbol, beat, column))
        return result

    def _push_difficulty(
        self, difficulty: StepDifficulty | None, data: StepManiaData
    ) -> None:
        if difficulty is not None and difficulty.notes:
            if "STEPSTYPE" in self._diff_metadata:
                difficulty.chart_type = self._chart_type(
                    self._diff_metadata["STEPSTYPE"]
                )
            if "DIFFICULTY" in self._diff_metadata:
                difficulty.name = self._diff_metadata["DIFFICULTY"]
            if "CREDIT" in self._diff_metadata:
                difficulty.charter = self._diff_metadata["CREDIT"]
            data.difficulties.append(difficulty)
        self._diff_metadata.clear()

    def parse_step_mania_file(self, content: str) -> StepManiaData:
        self._diff_metadata = {}
        data = StepManiaData()
        state = "metadata"
        working: StepDifficulty | None = None
        current_measure = 0
        measure: list[str] = []
        header_lines = 0

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("//"):
                continue

            if state == "metadata":
                if line.startswith("#BPMS:"):
                    data.timing_points.extend(self._parse_timing_points(line))
                    state = "metadata" if line.endswith(";") else "timing"
                elif line.startswith("#STOPS:"):
                    data.stops.extend(self._parse_stops(line))
                    state = "metadata" if line.endswith(";") else "stops"
                elif line.startswith("#NOTES:"):
                    self._push_difficulty(working, data)
                    working = StepDifficulty("", "", 0, StepManiaChartType.UNKNOWN)
                    current_measure = 0
                    measure = []
                    header_lines = 0
                    state = "notes"
                elif line.startswith("#"):
                    self._parse_metadata_line(line[1:], data.metadata)
                continue

            if state == "timing":
                if line == ";":
                    state = "metadata"
                else:
                    data.timing_points.extend(self._parse_timing_points(line))
                    if line.endswith(";"):
                        state = "metadata"
                continue

            if state == "stops":
                if line == ";":
                    state = "metadata"
                else:
                    data.stops.extend(self._parse_stops(line))
                    if line.endswith(";"):
                        state = "metadata"
                continue

            if state != "notes" or working is None:
                continue
            if line == "#NOTES:":
                continue
            line = line.split("//", 1)[0].strip()
            if ":" in line:
                value = line.replace(":", "").strip()
                if header_lines == 0:
                    working.chart_type = self._chart_type(value)
                elif header_lines == 1:
                    working.charter = value
                elif header_lines == 2:
                    working.name = value
                elif header_lines == 3:
                    working.difficulty_rating = self._parse_int(
                        value, "difficulty rating"
                    )
                header_lines += 1
                continue

            if line in (",", ";"):
                working.notes.extend(self._parse_measure(measure, current_measure))
                measure = []
                current_measure += 1
                if line == ";":
                    state = "metadata"
            else:
                measure.append(line)

        self._push_difficulty(working, data)
        data.timing_points = self._synchronize_timing_points(
            data.stops, data.timing_points
        )
        return data

    @staticmethod
    def _synchronize_timing_points(
        stops: list[StepStop], points: list[StepTimingPoint]
    ) -> list[StepTimingPoint]:
        if len(points) < 2:
            return points
        if len(stops) <= 1:
            for index in range(1, len(points)):
                previous = points[index - 1]
                current = points[index]
                previous.end_beat = current.start_beat
                previous.end_timestamp = previous.start_timestamp + (
                    previous.end_beat - previous.start_beat
                ) / (previous.bpm / 60)
                current.start_timestamp = previous.end_timestamp
            points[-1].end_beat = float("inf")
            points[-1].end_timestamp = float("inf")
            return points

        timing_index = 1
        stop_index = 0
        while timing_index < len(points) or stop_index < len(stops):
            previous = points[timing_index - 1]
            if timing_index == len(points):
                current_stop_time = 0.0
                while stop_index < len(stops):
                    stop = stops[stop_index]
                    stop.start_timestamp = (
                        previous.start_timestamp
                        + (stop.start_beat - previous.start_beat)
                        / (previous.bpm / 60)
                        + current_stop_time
                    )
                    current_stop_time += stop.duration
                    stop_index += 1
                continue
            if stop_index == len(stops):
                while timing_index < len(points):
                    current = points[timing_index]
                    previous = points[timing_index - 1]
                    previous.end_beat = current.start_beat
                    previous.end_timestamp += (
                        previous.end_beat - previous.start_beat
                    ) / (previous.bpm / 60)
                    current.start_timestamp = previous.end_timestamp
                    current.end_timestamp = current.start_timestamp
                    timing_index += 1
                    if timing_index == len(points):
                        current.end_timestamp = float("inf")
                        current.end_beat = float("inf")
                continue

            current = points[timing_index]
            stop = stops[stop_index]
            previous.end_beat = current.start_beat
            if stop.start_beat < previous.end_beat:
                stop.start_timestamp = previous.end_timestamp + (
                    stop.start_beat - previous.start_beat
                ) / (previous.bpm / 60)
                previous.end_timestamp += stop.duration
                stop_index += 1
            else:
                previous.end_timestamp += (
                    previous.end_beat - previous.start_beat
                ) / (previous.bpm / 60)
                current.start_timestamp = previous.end_timestamp
                current.end_timestamp = current.start_timestamp
                timing_index += 1
        return points

    @staticmethod
    def _step_stop_at_beat(beat: float, stops: list[StepStop]) -> StepStop | None:
        result = None
        for stop in stops:
            if stop.start_beat < beat:
                result = stop
        return result

    @classmethod
    def _beat_to_time(
        cls,
        beat: float,
        offset: float,
        points: list[StepTimingPoint],
        stops: list[StepStop],
    ) -> float:
        timestamp = 0.0
        for point in points:
            if point.start_beat <= beat < point.end_beat:
                stop = cls._step_stop_at_beat(beat, stops)
                start_beat = point.start_beat
                start_time = point.start_timestamp
                if stop is not None and stop.start_beat > point.start_beat:
                    start_beat = stop.start_beat
                    start_time = stop.start_timestamp + stop.duration
                timestamp = start_time + (beat - start_beat) / (point.bpm / 60)
        return timestamp * 1000 - offset * 1000

    @classmethod
    def _convert_step_notes(
        cls,
        offset: float,
        chart_type: StepManiaChartType,
        notes: list[StepNote],
        timing_points: list[StepTimingPoint],
        stops: list[StepStop],
    ) -> list[SongNoteData]:
        if chart_type == StepManiaChartType.DANCE_SINGLE:
            hold_starts = [-1.0] * 4
        elif chart_type == StepManiaChartType.DANCE_DOUBLE:
            hold_starts = [-1.0] * 8
        else:
            return []

        result = []
        for note in notes:
            time = cls._beat_to_time(note.beat, offset, timing_points, stops)
            if note.note_type in (StepManiaNoteType.HEAD, StepManiaNoteType.ROLL):
                hold_starts[note.column] = time
                continue

            converted = SongNoteData(time, note.column)
            if note.note_type == StepManiaNoteType.MINE:
                converted.kind = "mine"
            elif note.note_type == StepManiaNoteType.FAKE:
                converted.kind = "fake"
            elif note.note_type == StepManiaNoteType.TAIL:
                hold_start = hold_starts[note.column]
                converted.time = hold_start
                converted.length = time - hold_start if hold_start != -1 else 0
                hold_starts[note.column] = -1

            if chart_type == StepManiaChartType.DANCE_DOUBLE:
                converted.data = (
                    note.column + 4 if note.column < 4 else note.column - 4
                )
            elif converted.data >= 4:
                converted.data -= 4
            result.append(converted)
        return result

    @staticmethod
    def migrate_chart_metadata(data: StepManiaData) -> SongMetadata:
        metadata = SongMetadata(data.metadata.title, data.metadata.artist)
        metadata.play_data.stage = "mainStage"
        metadata.play_data.characters = SongCharacterData("bf", "gf", "dad")
        metadata.generated_by = "Chart Editor Import (StepMania)"
        metadata.play_data.song_variations = []
        for difficulty in data.difficulties:
            if difficulty.chart_type == StepManiaChartType.UNKNOWN:
                continue
            metadata.play_data.difficulties.append(difficulty.name)
            metadata.play_data.ratings[difficulty.name] = (
                difficulty.difficulty_rating
            )
        metadata.charter = data.metadata.credit or None
        metadata.time_changes = [
            SongTimeChange(point.start_timestamp * 1000, point.bpm, beat_time=point.start_beat)
            for point in data.timing_points
        ]
        return metadata

    @classmethod
    def migrate_chart_data(cls, data: StepManiaData) -> SongChartData:
        scroll_speeds: dict[str, float] = {}
        note_map: dict[str, list[SongNoteData]] = {}
        for difficulty in data.difficulties:
            if difficulty.chart_type == StepManiaChartType.UNKNOWN:
                continue
            scroll_speeds[difficulty.name] = DEFAULT_SCROLL_SPEED
            note_map[difficulty.name] = cls._convert_step_notes(
                data.metadata.offset,
                difficulty.chart_type,
                difficulty.notes,
                data.timing_points,
                data.stops,
            )
        return SongChartData(scroll_speeds, [], note_map)
