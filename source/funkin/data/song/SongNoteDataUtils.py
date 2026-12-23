"""Note stacking and overwrite operations ported from SongNoteDataUtils.hx."""

from __future__ import annotations

from funkin.data.song.SongData import SongNoteData


class SongNoteDataUtils:
    CHUNK_INTERVAL_MS = 2500.0

    # Special note kinds (the chart's "k" field) that replace the character's
    # normal sing animation when the note is hit. Tankman's "UGH" moments in
    # the Ugh chart are lane-6 notes with kind "ugh".
    NOTE_KIND_ANIMATIONS = {
        "ugh": "ugh",
        "hehPretty": "hehPretty",
        "hehPrettyGood": "hehPrettyGood",   # stress chart kind == tankman anim name
    }

    @classmethod
    def sing_animation_for(cls, note: SongNoteData, default_animation: str) -> str:
        """Animation to play for a hit note: its kind's override, else default."""
        kind = getattr(note, "kind", None)
        return cls.NOTE_KIND_ANIMATIONS.get(kind, default_animation) if kind else default_animation

    @classmethod
    def is_special_animation(cls, animation_name: str) -> bool:
        """True for kind animations that must play out fully (not be cut off
        by the normal sing-hold timer or the next idle beat)."""
        return animation_name in cls.NOTE_KIND_ANIMATIONS.values()

    @staticmethod
    def do_notes_stack(
        note_a: SongNoteData, note_b: SongNoteData, threshold: float = 0.0
    ) -> bool:
        if note_a.data != note_b.data:
            return False
        if threshold == 0:
            return abs(note_a.time - note_b.time) < 1
        step_diff = abs(note_a.get_step_time() - note_b.get_step_time())
        return step_diff <= threshold + 0.001

    @classmethod
    def list_stacked_notes(
        cls,
        notes: list[SongNoteData],
        threshold: float,
        include_overlapped: bool = True,
        overlapped: list[SongNoteData] | None = None,
    ) -> list[SongNoteData]:
        chunks: list[list[SongNoteData]] = [[]]
        chunk_time = 0.0
        for note in notes:
            if note is None:
                continue
            while note.time >= chunk_time + cls.CHUNK_INTERVAL_MS:
                chunk_time += cls.CHUNK_INTERVAL_MS
                chunks.append([])
            chunks[-1].append(note)

        stacked: list[SongNoteData] = []
        for chunk in chunks:
            for index, note_i in enumerate(chunk[:-1]):
                for note_j in chunk[index + 1 :]:
                    if not cls.do_notes_stack(note_i, note_j, threshold):
                        continue
                    if note_i not in stacked:
                        if include_overlapped:
                            stacked.append(note_i)
                        if overlapped is not None and note_i not in overlapped:
                            overlapped.append(note_i)
                    if note_j not in stacked:
                        stacked.append(note_j)
        return stacked

    @classmethod
    def concat_overwrite(
        cls,
        lhs: list[SongNoteData],
        rhs: list[SongNoteData],
        overwritten_notes: list[SongNoteData] | None = None,
        threshold: float = 0.0,
    ) -> list[SongNoteData]:
        if rhs is None or not rhs:
            return lhs
        if not lhs:
            return rhs

        result = list(lhs)
        for note_b in rhs:
            for index, note_a in enumerate(lhs):
                if not cls.do_notes_stack(note_a, note_b, threshold):
                    continue
                if note_a.length <= note_b.length:
                    if overwritten_notes is not None:
                        overwritten_notes.append(result[index].clone())
                    result[index] = note_b
                break
            else:
                result.append(note_b)
        return result