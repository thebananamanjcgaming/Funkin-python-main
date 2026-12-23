"""System clipboard access backed by Pygame's platform clipboard API."""

from __future__ import annotations

import pygame


class ClipboardUtil:
    @staticmethod
    def get_clipboard() -> str:
        if not pygame.scrap.get_init():
            pygame.scrap.init()
        data = pygame.scrap.get(pygame.SCRAP_TEXT)
        if data is None:
            return ""
        if isinstance(data, bytes):
            return data.split(b"\0", 1)[0].decode("utf-8")
        return str(data)

    @staticmethod
    def set_clipboard(text: str) -> str:
        if not pygame.scrap.get_init():
            pygame.scrap.init()
        pygame.scrap.put(pygame.SCRAP_TEXT, text.encode("utf-8") + b"\0")
        return text
