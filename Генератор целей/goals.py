#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Создаёт шаблон "Цели <ТЕКУЩИЙ ГОД>" в виде картинки A4 (портрет),
рисует блок целей + календарь на текущий год (светло-серым),
затем конвертирует картинку в PDF A4 и сохраняет в текущем каталоге:
"Цели <ТЕКУЩИЙ ГОД>.pdf"

Зависимости:
  pip install pillow reportlab
"""

import os
import calendar
import datetime
from PIL import Image, ImageDraw, ImageFont

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader


def find_cyrillic_font():
    """Пытаемся найти шрифт с поддержкой кириллицы."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def draw_centered_text(draw, text, y, font, fill, img_w):
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    x = (img_w - text_w) // 2
    draw.text((x, y), text, font=font, fill=fill)


def mm_to_px(mm, dpi):
    return int(round(mm * dpi / 25.4))


def create_a4_image(dpi=300, bg="white"):
    # A4: 210 x 297 мм
    w = mm_to_px(210, dpi)
    h = mm_to_px(297, dpi)
    return Image.new("RGB", (w, h), bg)


def draw_goal_categories(draw, img_w, img_h, fonts, year):
    """
    Верхняя половина: заголовок + 6 категорий (2 строки по 3 колонки),
    под каждой 5 строк.
    Доработки:
      - порядок категорий по ТЗ
      - выравнивание по высоте: линия под заголовком категории рисуется
        на фиксированной высоте, а не по bbox текста (который пляшет).
    """
    margin = int(img_w * 0.08)
    top = int(img_h * 0.08)
    block_bottom = int(img_h * 0.46)

    title_text = f"Цели {year}"
    draw_centered_text(draw, title_text, top, fonts["title"], fill=(0, 0, 0), img_w=img_w)

    y0 = top + int(fonts["title"].size * 1.8)

    cols = 3
    rows = 2
    gap_x = int(img_w * 0.04)
    gap_y = int(img_h * 0.04)

    avail_w = img_w - 2 * margin
    cell_w = (avail_w - gap_x * (cols - 1)) // cols

    avail_h = block_bottom - y0
    cell_h = (avail_h - gap_y * (rows - 1)) // rows

    # Порядок категорий строго по ТЗ:
    categories = [
        ("Здоровье", (220, 80, 60)),         # красный (оставил как было, можно менять)
        ("Семья", (50, 160, 90)),            # зелёный
        ("Путешествия", (160, 100, 200)),    # фиолетовый
        ("Дом", (90, 90, 90)),               # серый
        ("Карьера", (58, 99, 174)),          # синий
        ("Саморазвитие", (230, 160, 60)),    # оранжевый
    ]

    line_color = (0, 0, 0)
    line_w = max(2, img_w // 900)

    # Фиксированная высота строки заголовка категории
    # (чтобы все заголовки в одной строке были на одной высоте).
    cat_cap_h = draw.textbbox((0, 0), "Hg", font=fonts["cat"])[3]  # стабильнее, чем bbox конкретного слова
    underline_pad = int(img_h * 0.004)
    after_underline_pad = int(img_h * 0.015)

    for idx, (name, color) in enumerate(categories):
        r = idx // cols
        c = idx % cols
        x = margin + c * (cell_w + gap_x)
        y = y0 + r * (cell_h + gap_y)

        # Заголовок категории
        draw.text((x, y), name, font=fonts["cat"], fill=color)

        # Цветная полоска на фиксированной высоте
        underline_y = y + cat_cap_h + underline_pad
        draw.line((x, underline_y, x + cell_w, underline_y), fill=color, width=max(3, line_w + 2))

        # 5 линий для записи целей
        lines_top = underline_y + after_underline_pad
        lines_gap = int(cell_h * 0.14)
        for i in range(5):
            ly = lines_top + i * lines_gap
            draw.line((x, ly, x + cell_w, ly), fill=line_color, width=line_w)

    # разделительная линия
    sep_y = block_bottom + int(img_h * 0.01)
    draw.line((margin, sep_y, img_w - margin, sep_y), fill=(200, 200, 200), width=max(2, line_w))


def draw_year_calendar(draw, img_w, img_h, fonts, year):
    """
    Нижняя часть: 12 месяцев сеткой 3x4.
    Доработки:
      - уменьшаем шрифты в календариках
      - "уменьшаем ширину столбцов ~ в 1.5 раза" -> уменьшаем ширину всей сетки месяца в 1.5 раза
        (внутри ячейки), центрируем: вокруг каждого месяца появляется свободное пространство
      - добавляем подписи столбцов: пн, вт, ср, чт, пт, сб, вс
    """
    cal = calendar.Calendar(firstweekday=0)  # 0 = Monday в calendar.Calendar

    margin = int(img_w * 0.08)
    top = int(img_h * 0.50)
    bottom = int(img_h * 0.95)

    cols = 3
    rows = 4
    gap_x = int(img_w * 0.03)
    gap_y = int(img_h * 0.02)

    avail_w = img_w - 2 * margin
    avail_h = bottom - top

    cell_w = (avail_w - gap_x * (cols - 1)) // cols
    cell_h = (avail_h - gap_y * (rows - 1)) // rows

    grid_color = (190, 190, 190)
    text_color = (160, 160, 160)
    month_title_color = (0, 0, 0)

    months_ru = [
        "Январь", "Февраль", "Март",
        "Апрель", "Май", "Июнь",
        "Июль", "Август", "Сентябрь",
        "Октябрь", "Ноябрь", "Декабрь",
    ]

    weekdays = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

    # Внутренняя сетка: 7 колонок x (1 строка заголовка дней + 6 недель) = 7 строк
    cols_days = 7
    week_rows = 6
    total_rows = 1 + week_rows

    for m in range(1, 13):
        idx = m - 1
        r = idx // cols
        c = idx % cols

        cell_x0 = margin + c * (cell_w + gap_x)
        cell_y0 = top + r * (cell_h + gap_y)
        cell_x1 = cell_x0 + cell_w
        cell_y1 = cell_y0 + cell_h

        # Название месяца
        draw.text((cell_x0, cell_y0), months_ru[idx], font=fonts["month"], fill=month_title_color)

        title_bbox = draw.textbbox((cell_x0, cell_y0), months_ru[idx], font=fonts["month"])
        grid_top = title_bbox[3] + int(img_h * 0.006)

        # Сетка месяца делаем уже в 1.5 раза и центрируем по X, чтобы было "воздуха" вокруг
        grid_w = cell_w / 1.5
        grid_x0 = cell_x0 + (cell_w - grid_w) / 2
        grid_x1 = grid_x0 + grid_w

        grid_y0 = grid_top + int(img_h * 0.004)
        grid_y1 = cell_y1

        cw = (grid_x1 - grid_x0) / cols_days
        rh = (grid_y1 - grid_y0) / total_rows

        # Внешняя рамка
        draw.rectangle((grid_x0, grid_y0, grid_x1, grid_y1), outline=grid_color, width=1)

        # Вертикальные линии
        for i in range(1, cols_days):
            xx = grid_x0 + i * cw
            draw.line((xx, grid_y0, xx, grid_y1), fill=grid_color, width=1)

        # Горизонтальные линии (включая отделение строки заголовков дней недели)
        for j in range(1, total_rows):
            yy = grid_y0 + j * rh
            draw.line((grid_x0, yy, grid_x1, yy), fill=grid_color, width=1)

        # Заголовки дней недели (верхняя строка)
        for i, wd in enumerate(weekdays):
            tx = grid_x0 + i * cw + int(cw * 0.18)
            ty = grid_y0 + int(rh * 0.10)
            draw.text((tx, ty), wd, font=fonts["weekday"], fill=text_color)

        # Числа дней
        month_weeks = cal.monthdayscalendar(year, m)
        while len(month_weeks) < 6:
            month_weeks.append([0] * 7)

        for j, week in enumerate(month_weeks[:6]):  # 0..5
            for i, day in enumerate(week):
                if day == 0:
                    continue
                tx = grid_x0 + i * cw + int(cw * 0.18)
                ty = grid_y0 + (j + 1) * rh + int(rh * 0.10)  # +1, потому что строка 0 занята заголовками
                draw.text((tx, ty), str(day), font=fonts["day"], fill=text_color)


def image_to_pdf_a4(image_path, pdf_path):
    """Встраиваем картинку в PDF ровно на страницу A4."""
    page_w, page_h = A4
    c = canvas.Canvas(pdf_path, pagesize=A4)
    img = ImageReader(image_path)
    c.drawImage(img, 0, 0, width=page_w, height=page_h, preserveAspectRatio=True, anchor="c")
    c.showPage()
    c.save()


def main():
    year = datetime.date.today().year

    dpi = 300
    img = create_a4_image(dpi=dpi, bg="white")
    draw = ImageDraw.Draw(img)

    font_path = find_cyrillic_font()
    if font_path:
        # Чуть уменьшил шрифты календаря, чтобы точно влезали
        title_font = ImageFont.truetype(font_path, size=int(img.size[1] * 0.035))
        cat_font = ImageFont.truetype(font_path, size=int(img.size[1] * 0.022))
        month_font = ImageFont.truetype(font_path, size=int(img.size[1] * 0.016))
        weekday_font = ImageFont.truetype(font_path, size=int(img.size[1] * 0.007))
        day_font = ImageFont.truetype(font_path, size=int(img.size[1] * 0.008))
    else:
        title_font = ImageFont.load_default()
        cat_font = ImageFont.load_default()
        month_font = ImageFont.load_default()
        weekday_font = ImageFont.load_default()
        day_font = ImageFont.load_default()

    fonts = {
        "title": title_font,
        "cat": cat_font,
        "month": month_font,
        "weekday": weekday_font,
        "day": day_font,
    }

    draw_goal_categories(draw, img.size[0], img.size[1], fonts, year)
    draw_year_calendar(draw, img.size[0], img.size[1], fonts, year)

    png_name = f"Цели {year}.png"
    img.save(png_name, "PNG", optimize=True)

    pdf_name = f"Цели {year}.pdf"
    image_to_pdf_a4(png_name, pdf_name)

    print(f"Готово: {pdf_name}")
    # Если PNG не нужен:
    # os.remove(png_name)


if __name__ == "__main__":
    main()
