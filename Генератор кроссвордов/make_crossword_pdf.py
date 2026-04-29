#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import os
import random
import re
import sys
from collections import defaultdict

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


# =========================================================
# Модели
# =========================================================

class Entry:
    def __init__(self, number, word, clue):
        self.number = number
        self.word = word
        self.clue = clue


class Placement:
    def __init__(self, entry, row, col, direction):
        self.entry = entry          # Entry
        self.row = row              # стартовая строка
        self.col = col              # стартовый столбец
        self.direction = direction  # "across" / "down"


# =========================================================
# Парсинг входа
# =========================================================

def parse_input_file(path):
    entries = []

    with open(path, "r", encoding="utf-8") as f:
        for line_no, raw_line in enumerate(f, start=1):
            line = raw_line.strip()
            if not line:
                continue

            parts = re.split(r"\s+-\s+", line, maxsplit=1)
            if len(parts) != 2:
                raise ValueError(
                    f"Строка {line_no}: ожидается формат 'слово - вопрос', получено: {raw_line.rstrip()}"
                )

            word = parts[0].strip().replace("ё", "е").replace("Ё", "Е").upper()
            clue = parts[1].strip()

            if not re.match(r"^[A-ZА-Я]+$", word):
                raise ValueError(
                    f"Строка {line_no}: слово '{word}' должно содержать только буквы без пробелов и дефисов."
                )

            entries.append(Entry(len(entries) + 1, word, clue))

    if len(entries) < 2:
        raise ValueError("Нужно минимум 2 слова.")

    return entries


# =========================================================
# Работа с сеткой
# =========================================================

def cell_positions(placement):
    """
    Возвращает список координат клеток слова:
    [(row, col, ch), ...]
    """
    result = []
    for i, ch in enumerate(placement.entry.word):
        if placement.direction == "across":
            result.append((placement.row, placement.col + i, ch))
        else:
            result.append((placement.row + i, placement.col, ch))
    return result


def placement_bounds(placement):
    cells = cell_positions(placement)
    rows = [r for r, _, _ in cells]
    cols = [c for _, c, _ in cells]
    return min(rows), max(rows), min(cols), max(cols)


def build_board_map(placements):
    """
    board[(r, c)] = буква
    owners[(r, c)] = список Placement, которым принадлежит клетка
    """
    board = {}
    owners = defaultdict(list)

    for p in placements:
        for r, c, ch in cell_positions(p):
            board[(r, c)] = ch
            owners[(r, c)].append(p)

    return board, owners


def get_start_end_guards(placement):
    """
    Клетки до и после слова должны быть пустыми.
    """
    if placement.direction == "across":
        before = (placement.row, placement.col - 1)
        after = (placement.row, placement.col + len(placement.entry.word))
    else:
        before = (placement.row - 1, placement.col)
        after = (placement.row + len(placement.entry.word), placement.col)

    return before, after


def perpendicular_neighbors(direction, r, c):
    """
    Для горизонтального слова проверяем верх/низ,
    для вертикального — лево/право.
    """
    if direction == "across":
        return [(r - 1, c), (r + 1, c)]
    return [(r, c - 1), (r, c + 1)]


def placement_fits(candidate, placements):
    """
    Проверяет классические правила:
    - буквы либо ложатся в пустые клетки, либо совпадают
    - слова не соприкасаются боками, если это не пересечение
    - до и после слова клетка пустая
    - должно быть хотя бы одно пересечение, если это не первое слово
    - нельзя накладывать слова в одном направлении по одной линии
    """
    board, owners = build_board_map(placements)
    candidate_cells = cell_positions(candidate)

    if placements:
        crossing_count = 0
    else:
        crossing_count = 1

    # Проверка старт/финиш
    before, after = get_start_end_guards(candidate)
    if before in board or after in board:
        return False

    for r, c, ch in candidate_cells:
        if (r, c) in board:
            if board[(r, c)] != ch:
                return False

            # В одной клетке допускается пересечение только разных направлений
            for owner in owners[(r, c)]:
                if owner.direction == candidate.direction:
                    return False

            crossing_count += 1
        else:
            # Если клетка пустая, перпендикулярные соседи тоже должны быть пустыми,
            # иначе слова "слипнутся" боками
            for nr, nc in perpendicular_neighbors(candidate.direction, r, c):
                if (nr, nc) in board:
                    return False

    return crossing_count > 0


def generate_candidates(entry, placements):
    """
    Генерация возможных размещений по совпадающим буквам.
    """
    if not placements:
        # Первое слово кладём горизонтально
        return [Placement(entry, 0, 0, "across")]

    board, _ = build_board_map(placements)
    board_cells = list(board.items())
    candidates = []

    for idx_word, ch_word in enumerate(entry.word):
        for (r, c), ch_board in board_cells:
            if ch_word != ch_board:
                continue

            # Если на доске уже есть горизонтальное слово через эту клетку,
            # пробуем вертикальное. И наоборот.
            dirs_present = set()
            for p in placements:
                for rr, cc, _ in cell_positions(p):
                    if rr == r and cc == c:
                        dirs_present.add(p.direction)

            for direction in ("across", "down"):
                if direction in dirs_present:
                    continue

                if direction == "across":
                    row = r
                    col = c - idx_word
                else:
                    row = r - idx_word
                    col = c

                candidates.append(Placement(entry, row, col, direction))

    # Удаление дублей
    uniq = {}
    for p in candidates:
        key = (p.row, p.col, p.direction)
        uniq[key] = p

    return list(uniq.values())


def crossword_score(placements):
    """
    Чем меньше площадь и чем больше пересечений, тем лучше.
    """
    if not placements:
        return -10**9

    board, owners = build_board_map(placements)
    rows = [r for r, _ in board]
    cols = [c for _, c in board]

    height = max(rows) - min(rows) + 1
    width = max(cols) - min(cols) + 1
    area = width * height

    crossings = 0
    for cell, lst in owners.items():
        if len(lst) > 1:
            crossings += 1

    # Небольшой штраф за слишком вытянутую форму
    aspect_penalty = abs(width - height)

    return crossings * 50 - area - aspect_penalty * 2


def try_build_crossword(entries, seed=0):
    """
    Backtracking с сортировкой по длине слова.
    """
    rng = random.Random(seed)
    words = sorted(entries, key=lambda e: (-len(e.word), e.word))
    placements = []

    def backtrack(index):
        if index == len(words):
            return True

        entry = words[index]
        candidates = generate_candidates(entry, placements)

        # Перемешаем одинаково при одном seed, потом отсортируем по локальному качеству
        rng.shuffle(candidates)

        scored = []
        for cand in candidates:
            if placement_fits(cand, placements):
                tmp = placements + [cand]
                scored.append((crossword_score(tmp), cand))

        scored.sort(key=lambda x: x[0], reverse=True)

        for _, cand in scored[:80]:
            placements.append(cand)
            if backtrack(index + 1):
                return True
            placements.pop()

        return False

    ok = backtrack(0)
    return placements if ok else None


def build_crossword(entries, attempts=60):
    """
    Несколько попыток с разными seed.
    """
    best = None
    best_score = -10**9

    for seed in range(attempts):
        placements = try_build_crossword(entries, seed=seed)
        if placements is None:
            continue

        score = crossword_score(placements)
        if score > best_score:
            best = placements
            best_score = score

    if best is None:
        raise ValueError(
            "Не удалось разместить все слова в одном классическом кроссворде. "
            "Обычно это значит, что часть слов вообще не пересекается с остальными."
        )

    return normalize_placements(best)


def normalize_placements(placements):
    """
    Сдвигаем сетку в положительные координаты с небольшим отступом.
    """
    board, _ = build_board_map(placements)
    min_row = min(r for r, _ in board)
    min_col = min(c for _, c in board)

    shift_row = -min_row + 1
    shift_col = -min_col + 1

    result = []
    for p in placements:
        result.append(
            Placement(
                entry=p.entry,
                row=p.row + shift_row,
                col=p.col + shift_col,
                direction=p.direction,
            )
        )
    return result


# =========================================================
# Нумерация
# =========================================================

def numbering(placements):
    """
    Возвращает:
    start_numbers[(row, col)] = номер
    across_entries = [(num, entry), ...]
    down_entries   = [(num, entry), ...]
    """
    starts = []

    for p in placements:
        starts.append((p.row, p.col, p.direction, p.entry))

    starts.sort(key=lambda x: (x[0], x[1], 0 if x[2] == "across" else 1))

    start_numbers = {}
    cell_to_num = {}
    across_entries = []
    down_entries = []
    next_num = 1

    for row, col, direction, entry in starts:
        if (row, col) not in cell_to_num:
            cell_to_num[(row, col)] = next_num
            start_numbers[(row, col)] = next_num
            next_num += 1

        num = cell_to_num[(row, col)]
        if direction == "across":
            across_entries.append((num, entry))
        else:
            down_entries.append((num, entry))

    return start_numbers, across_entries, down_entries


# =========================================================
# Шрифт
# =========================================================

def register_cyrillic_font():
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/Library/Fonts/Arial.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/DejaVuSans.ttf",
    ]

    for path in candidates:
        if os.path.exists(path):
            font_name = "CrosswordFont"
            try:
                pdfmetrics.registerFont(TTFont(font_name, path))
            except Exception:
                pass
            return font_name

    raise RuntimeError(
        "Не найден TTF-шрифт с кириллицей. Установите DejaVu Sans или укажите путь к своему TTF."
    )


# =========================================================
# Подготовка данных для рисования
# =========================================================

def board_dimensions(placements):
    board, _ = build_board_map(placements)
    rows = [r for r, _ in board]
    cols = [c for _, c in board]
    return min(rows), max(rows), min(cols), max(cols)


def wrap_text(text, max_width, font_name, font_size):
    words = text.split()
    if not words:
        return [""]

    lines = []
    cur = words[0]

    for word in words[1:]:
        test = cur + " " + word
        if pdfmetrics.stringWidth(test, font_name, font_size) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = word

    lines.append(cur)
    return lines


# =========================================================
# Рисование половины страницы
# =========================================================

def draw_crossword_block(
    c,
    x,
    y,
    w,
    h,
    title,
    placements,
    start_numbers,
    across_entries,
    down_entries,
    font_name,
    show_letters=False,
):
    """
    Рисует один блок:
    слева — сетка
    справа — вопросы
    """
    board, _ = build_board_map(placements)
    min_row, max_row, min_col, max_col = board_dimensions(placements)

    grid_rows = max_row - min_row + 1
    grid_cols = max_col - min_col + 1

    title_h = 18
    inner_pad = 8
    clues_w = max(170, w * 0.34)
    grid_area_w = w - clues_w - inner_pad * 3
    grid_area_h = h - title_h - inner_pad * 2

    cell_size = min(grid_area_w / grid_cols, grid_area_h / grid_rows)
    cell_size = min(cell_size, 24)

    if cell_size < 8:
        raise ValueError("Сетка слишком большая для половины страницы A4.")

    grid_w = grid_cols * cell_size
    grid_h = grid_rows * cell_size

    grid_x = x + inner_pad
    grid_y = y + h - title_h - inner_pad - grid_h

    clues_x = x + inner_pad * 2 + grid_area_w
    clues_y_top = y + h - title_h - inner_pad
    clues_w_real = w - (clues_x - x) - inner_pad

    # Заголовок
    c.setFont(font_name, 12)
    c.drawString(x + inner_pad, y + h - 14, title)

    # Рисуем только занятые клетки
    for (r, col), ch in board.items():
        draw_col = col - min_col
        draw_row = r - min_row

        px = grid_x + draw_col * cell_size
        py = grid_y + (grid_rows - 1 - draw_row) * cell_size

        c.setLineWidth(1)
        c.rect(px, py, cell_size, cell_size, stroke=1, fill=0)

        if (r, col) in start_numbers:
            num_font = max(5, cell_size * 0.18)
            c.setFont(font_name, num_font)
            c.drawString(px + 1.5, py + cell_size - num_font - 1, str(start_numbers[(r, col)]))

        if show_letters:
            letter_font = max(8, cell_size * 0.52)
            c.setFont(font_name, letter_font)
            tw = pdfmetrics.stringWidth(ch, font_name, letter_font)
            c.drawString(px + (cell_size - tw) / 2, py + cell_size * 0.22, ch)

     # Вопросы

    def clues_fit(font_size):
        """
        Только проверяет, поместятся ли вопросы.
        Ничего не рисует.
        """
        y_cur = clues_y_top
        line_h = font_size + 2

        def check_section(items, y_cur):
            y_cur -= line_h + 2  # заголовок секции

            for num, entry in items:
                text = f"{num}. {entry.clue}"
                lines = wrap_text(text, clues_w_real, font_name, font_size)

                for _ in lines:
                    if y_cur < y + 6:
                        return False, y_cur
                    y_cur -= line_h

                y_cur -= 2

            return True, y_cur

        ok1, y_cur = check_section(across_entries, y_cur)
        if not ok1:
            return False

        y_cur -= 4

        ok2, y_cur = check_section(down_entries, y_cur)
        return ok2


    def draw_clues(font_size):
        """
        Рисует вопросы один раз выбранным размером шрифта.
        """
        y_cur = clues_y_top
        line_h = font_size + 2

        def draw_section(header, items, y_cur):
            c.setFont(font_name, font_size)
            c.drawString(clues_x, y_cur, header)
            y_cur -= line_h + 2

            for num, entry in items:
                text = f"{num}. {entry.clue}"
                lines = wrap_text(text, clues_w_real, font_name, font_size)

                for line in lines:
                    c.drawString(clues_x, y_cur, line)
                    y_cur -= line_h

                y_cur -= 2

            return y_cur

        y_cur = draw_section("По горизонтали:", across_entries, y_cur)
        y_cur -= 4
        y_cur = draw_section("По вертикали:", down_entries, y_cur)

        return True


    # Подбираем размер шрифта БЕЗ рисования
    chosen_fs = 6
    for fs in range(10, 5, -1):  # 10, 9, 8, 7, 6
        if clues_fit(fs):
            chosen_fs = fs
            break

    # Рисуем только один раз
    draw_clues(chosen_fs)
    return True


# =========================================================
# Генерация PDF
# =========================================================

def build_pdf(output_pdf, placements):
    page_w, page_h = A4
    c = canvas.Canvas(output_pdf, pagesize=A4)
    font_name = register_cyrillic_font()

    start_numbers, across_entries, down_entries = numbering(placements)

    margin = 24
    gap = 12
    half_h = (page_h - margin * 2 - gap) / 2

    # Верхняя половина — пустой
    draw_crossword_block(
        c=c,
        x=margin,
        y=margin + half_h + gap,
        w=page_w - 2 * margin,
        h=half_h,
        title="Кроссворд",
        placements=placements,
        start_numbers=start_numbers,
        across_entries=across_entries,
        down_entries=down_entries,
        font_name=font_name,
        show_letters=False,
    )

    # Нижняя половина — заполненный
    draw_crossword_block(
        c=c,
        x=margin,
        y=margin,
        w=page_w - 2 * margin,
        h=half_h,
        title="Ответы",
        placements=placements,
        start_numbers=start_numbers,
        across_entries=across_entries,
        down_entries=down_entries,
        font_name=font_name,
        show_letters=True,
    )

    c.save()


# =========================================================
# CLI
# =========================================================

def main():
    parser = argparse.ArgumentParser(
        description="Создаёт классический кроссворд из всех слов файла и печатает его на A4: сверху пустой, снизу заполненный."
    )
    parser.add_argument("input_file", help="Текстовый файл формата: слово - вопрос")
    parser.add_argument("output_pdf", help="Выходной PDF")
    parser.add_argument(
        "--attempts",
        type=int,
        default=80,
        help="Количество попыток подобрать лучшую компоновку (по умолчанию 80)"
    )

    args = parser.parse_args()

    try:
        entries = parse_input_file(args.input_file)
        placements = build_crossword(entries, attempts=args.attempts)
        build_pdf(args.output_pdf, placements)
        print(f"PDF создан: {args.output_pdf}")
        return 0
    except Exception as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
