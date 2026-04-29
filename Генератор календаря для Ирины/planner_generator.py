import calendar
import math
import os
from datetime import datetime, date

from PIL import Image, ImageDraw, ImageFont
from fpdf import FPDF  # pip install fpdf


if __name__ == '__main__':

    pixels_per_mm = 11.811023622
    margin = 100
    top_margin = 200
    note_row_count = 10
    note_row_height = 50
    cell_font_size = 50
    cell_event_font_size = 20
    font_path = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
    dayname_color = (200, 200, 200)
    weekend_cell_color = (220, 220, 220)
    out_of_month_cell_color = (240, 240, 240)

    width = int(297 * pixels_per_mm)
    height = int(210 * pixels_per_mm)
    pdf = FPDF('P', 'pt', (width, height))
    pdf.set_auto_page_break(auto=True, margin=15)

    year = datetime.now().year

    month_name = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль',
                  'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']

    events = [
        (6, 2, 'День рождения Ирины Гарш'),
        (18, 2, 'День рождения Дениса Гарш'),
        (23, 2, 'День рождения Ирины'),
        (28, 2, 'День рождения дяди Жени'),
        (1, 3, 'День рождения мамы'),
        (17, 3, 'День рождения дяди Володи'),
        (31, 3, 'День рождения Ольги Васильевны'),
        (1, 4, 'День рождения Влада Иванова'),
        (24, 4, 'День рождения Ромы'),
        (16, 5, 'День рождения Станислава'),
        (6, 6, 'День рождения Оксаны Арсентьевой'),
        (23, 7, 'День рождения Егора Гарш'),
        (5, 8, 'День рождения Любы Шароновой'),
        (21, 8, 'День рождения Машеньки'),
        (29, 8, 'День рождения Вадима Иванова'),
        (10, 9, 'День рождения Нади Ефимовой'),
        (21, 9, 'День рождения Кати Ивановой'),
        (28, 9, 'День рождения Кати Гарш'),
        (20, 10, 'День рождения Анечки'),
        (20, 10, 'День рождения Оксаны Платоновой'),
        (14, 11, 'День рождения Вики Платоновой'),
        (15, 11, 'День рождения Миши Иванова'),
        (16, 12, 'День рождения Лены Алексеевой'),
        (18, 12, 'День рождения Лены Ефимовой'),
        (18, 12, 'День рождения бабули Нины'),
        (24, 12, 'День рождения Татьяны Валерьевны'),
    ]

    for month in range(1, 13):
        img = Image.new('RGB', (width, height), 'white')
        d = ImageDraw.Draw(img)

        first_day_index = date(year, month, 1).weekday()
        days_in_month = calendar.monthrange(year, month)[1]
        days_in_prev_month = calendar.monthrange(year if month >= 2 else year - 1, month - 1 if month >= 2 else 12)[1]
        calendar_rows = int(math.ceil((first_day_index + days_in_month) / 7))

        cell_w = (width - 2 * margin) // 7
        cell_h = (height - 2 * margin - top_margin - note_row_count * note_row_height) // calendar_rows

        # Название месяца
        font = ImageFont.truetype(font_path, 100)
        d.text((margin, 50), f'{month_name[month - 1]} {year}', fill='black', font=font)

        # Название дней недели
        for i, day in enumerate(['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье']):
            x1 = margin + i * cell_w
            y1 = top_margin
            x2 = x1 + cell_w
            y2 = y1 + margin
            d.rectangle((x1, y1, x2, y2), fill=dayname_color, outline='black')
            day_font = ImageFont.truetype(font_path, 50)

            text_width, text_height = d.textsize(day, font=day_font)
            d.text((x1 + (cell_w - text_width) // 2, y1 + (margin - text_height) // 2), day, fill='black', font=day_font)

        # Строки для заметок
        for i in range(note_row_count):
            x1 = margin
            x2 = width - margin
            y = height - margin - note_row_height * i
            d.line((x1, y, x2, y), fill='black')

        # Ячейки дней недели
        for day in range(days_in_month):
            column_idx = (first_day_index + day) % 7
            cell_x = margin + column_idx * cell_w
            cell_y = top_margin + margin + (first_day_index + day) // 7 * cell_h
            cell_font = ImageFont.truetype(font_path, cell_font_size)
            cell_event_font = ImageFont.truetype(font_path, cell_event_font_size)

            rect_color = weekend_cell_color if column_idx in [5, 6] else 'white'
            d.rectangle((cell_x, cell_y, cell_x + cell_w, cell_y + cell_h), fill=rect_color, outline='black')

            d.text((cell_x, cell_y), f'{str(day + 1).rjust(3)}', font=cell_font, fill='black')

            appropriate_events = list(filter(lambda x: x[0] == day + 1 and x[1] == month, events))
            this_day_events = ',\n'.join([ev[2] for ev in appropriate_events])
            d.text((cell_x + 70, cell_y + 10), this_day_events, font=cell_event_font, fill='black')

        # Ячейки дней прошлого месяца
        for day in range(first_day_index):
            cell_x = margin + day * cell_w
            cell_y = top_margin + margin
            cell_font = ImageFont.truetype(font_path, cell_font_size)

            rect_color = weekend_cell_color if day in [5, 6] else out_of_month_cell_color
            d.rectangle((cell_x, cell_y, cell_x + cell_w, cell_y + cell_h), fill=rect_color, outline='black')
            d.text((cell_x, cell_y), f'{days_in_prev_month - first_day_index + day + 1}', font=cell_font, fill='grey')

        # Ячейки дней следующего месяца
        next_month_days = (days_in_month + first_day_index) % 7
        if next_month_days > 0:
            for day in range(7 - next_month_days):
                column_idx = next_month_days + day
                cell_x = margin + column_idx * cell_w
                cell_y = top_margin + margin + (first_day_index + days_in_month + day) // 7 * cell_h
                cell_font = ImageFont.truetype(font_path, cell_font_size)

                rect_color = weekend_cell_color if day in [5, 6] else out_of_month_cell_color
                d.rectangle((cell_x, cell_y, cell_x + cell_w, cell_y + cell_h), fill=rect_color, outline='black')
                d.text((cell_x, cell_y), f'{day + 1}', font=cell_font, fill='grey')

        filename = '%02d.png' % month
        img.save(filename)

        pdf.add_page()
        pdf.image(filename, x=0, y=0, w=width, h=height)
        os.remove(filename)

    pdf.output('planner.pdf')
