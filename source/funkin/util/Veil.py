"""Full-screen colour washes without allocating a new surface every frame."""

import pygame

_surfaces: dict = {}


def draw_veil(screen, color, alpha: int) -> None:
    if alpha <= 0:
        return
    size = screen.get_size()
    veil = _surfaces.get(size)
    if veil is None:
        veil = _surfaces[size] = pygame.Surface(size)
    veil.fill(color)
    veil.set_alpha(min(255, alpha))
    screen.blit(veil, (0, 0))
