"""Bounding-box operations shared by PDF and photo extraction."""
from __future__ import annotations



def find_connected_boxes(
    mask,
    *,
    min_width_ratio: float = 0.035,
    min_height_ratio: float = 0.03,
    min_area_ratio: float = 0.0008,
    max_area_ratio: float = 0.18,
) -> list[tuple[int, int, int, int]]:
    width, height = mask.size
    pixels = mask.load()
    visited = bytearray(width * height)
    boxes: list[tuple[int, int, int, int]] = []
    min_width = max(28, int(width * min_width_ratio))
    min_height = max(22, int(height * min_height_ratio))
    min_area = max(500, int(width * height * min_area_ratio))
    max_area = int(width * height * max_area_ratio)

    for y in range(height):
        for x in range(width):
            index = y * width + x
            if visited[index] or pixels[x, y] < 128:
                continue

            stack = [(x, y)]
            visited[index] = 1
            left = right = x
            top = bottom = y
            count = 0

            while stack:
                current_x, current_y = stack.pop()
                count += 1
                left = min(left, current_x)
                right = max(right, current_x)
                top = min(top, current_y)
                bottom = max(bottom, current_y)

                for next_x, next_y in (
                    (current_x + 1, current_y),
                    (current_x - 1, current_y),
                    (current_x, current_y + 1),
                    (current_x, current_y - 1),
                ):
                    if next_x < 0 or next_y < 0 or next_x >= width or next_y >= height:
                        continue
                    next_index = next_y * width + next_x
                    if visited[next_index] or pixels[next_x, next_y] < 128:
                        continue
                    visited[next_index] = 1
                    stack.append((next_x, next_y))

            box_width = right - left + 1
            box_height = bottom - top + 1
            box_area = box_width * box_height
            if box_width < min_width or box_height < min_height:
                continue
            if box_area < min_area or box_area > max_area:
                continue

            boxes.append((left, top, right, bottom))

    return sorted(boxes, key=lambda box: (box[2] - box[0]) * (box[3] - box[1]), reverse=True)


def expand_box(box: tuple[int, int, int, int], image_width: int, image_height: int, *, padding: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = box
    return (
        max(0, left - padding),
        max(0, top - padding),
        min(image_width, right + padding),
        min(image_height, bottom + padding),
    )


def dedupe_boxes(boxes: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    kept: list[tuple[int, int, int, int]] = []
    for box in boxes:
        if all(box_iou(box, kept_box) < 0.55 for kept_box in kept):
            kept.append(box)

    return kept


def box_iou(left_box: tuple[int, int, int, int], right_box: tuple[int, int, int, int]) -> float:
    left = max(left_box[0], right_box[0])
    top = max(left_box[1], right_box[1])
    right = min(left_box[2], right_box[2])
    bottom = min(left_box[3], right_box[3])
    if right <= left or bottom <= top:
        return 0

    intersection = (right - left) * (bottom - top)
    left_area = (left_box[2] - left_box[0]) * (left_box[3] - left_box[1])
    right_area = (right_box[2] - right_box[0]) * (right_box[3] - right_box[1])
    union = left_area + right_area - intersection
    return intersection / union if union else 0
