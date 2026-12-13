"""Окна «Руководство» (вёрстка и Multi tool), «О нас» и «Изгиб текста»."""
from qtpy.QtCore import Qt
from qtpy.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QTextBrowser, QVBoxLayout

from rus_peanuts import __version__

from . import embedded

MULTITOOL_GUIDE_HTML = (
    "<h2>Multi tool: как подготовить стрипы</h2>"
    "<p>Multi tool режет Страницы сборника на отдельные стрипы, датирует их и умеет делать Квадрат. "
    "Всё, что он делает, кладётся в папку <b>result</b> рядом с программой (туда же сохраняет вёрстка). "
    "Файл с таким же именем перезаписывается без вопроса.</p>"

    "<h3>Обычный порядок</h3>"
    "<p><b>1. Собери Страницы.</b> В одну папку — сканы страниц сборника: на каждой либо три ежедневных "
    "выпуска, либо один воскресный. Имя воскресной Страницы начни с маленькой латинской буквы <code>w</code>, "
    "например <code>wpage_101.png</code>: так программа поймёт, что это один большой стрип. "
    "Подойдут PNG, JPG и GIF.</p>"
    "<p><b>2. Нарежь.</b> Выбери <b>Folder</b>, нажми <b>Browse</b> и укажи папку со Страницами. "
    "Поставь галочку <b>contrast</b>, выбери <b>Slice</b> и нажми <b>Go</b>. Из обычной Страницы получатся "
    "три стрипа сверху вниз: <code>page_100 0.png</code>, <code>page_100 1.png</code>, "
    "<code>page_100 2.png</code>. Из воскресной — один, с тем же именем.</p>"
    "<p><b>3. Датируй.</b> Поменяй папку на ту, где лежат нарезанные стрипы (обычно это <b>result</b>). "
    "В поле <b>Date</b> впиши дату первого стрипа, например <code>1963-04-08</code>, выбери <b>Date</b> "
    "и нажми <b>Go</b>. Стрипы по очереди получат имена <code>pe1963-04-08.png</code>, "
    "<code>pe1963-04-09.png</code> и дальше, каждый следующий на день позже. По такому имени вёрстка "
    "сама находит Перевод стрипа.</p>"
    "<p>Date берёт стрипы по номерам в именах файлов: <code>page_99</code> раньше <code>page_100</code>, "
    "а воскресная <code>wpage_101</code> встаёт между <code>page_100</code> и <code>page_102</code> — "
    "буква <code>w</code> порядку не мешает.</p>"
    "<p style='color:#b00020'><b>Внимание:</b> даты идут подряд, день за днём. Если в папке не хватает "
    "стрипа или лежит лишний, все даты после него съедут — проверь папку перед датировкой. "
    "Датированные стрипы ложатся в result рядом с нарезанными.</p>"

    "<h3>Другие случаи</h3>"
    "<p>• <b>Только контраст:</b> contrast и <b>Nothing</b>. Картинка сохранится как есть, только "
    "контрастнее (и в PNG, даже если была JPG).<br>"
    "• <b>Один файл:</b> переключи <b>Folder</b> на <b>File</b> — те же операции сделаются для одного "
    "файла. Основной режим — Folder.<br>"
    "• <b>Квадрат (Square):</b> ежедневный стрип перекладывается в два ряда: левая половина сверху, "
    "правая под ней. Работает правильно далеко не со всеми стрипами, поэтому всегда проверяй результат.</p>"

    "<h3>Что значат поля</h3>"
    "<p>• <b>Folder / File</b> — обработать все картинки папки (без вложенных папок) или один файл.<br>"
    "• <b>contrast</b> — светлый фон скана становится белым, тёмные линии — чёрными.<br>"
    "• <b>Date</b> — дата первого стрипа для операции Date, в виде ГГГГ-ММ-ДД.<br>"
    "• <b>Output zone</b> — итог: сколько файлов сохранено и в какую папку, или что пошло не так.</p>"
)


def multitool_guide_dialog(parent) -> QDialog:
    """Окно руководства по Multi tool (показывает его `show_multitool_guide`)."""
    dlg = QDialog(parent)
    dlg.setWindowTitle("Как работает Multi tool")
    dlg.resize(760, 640)
    dlg.setStyleSheet("QDialog { background-color: white; } "
                      "QTextBrowser { color: #111; font-size: 13px; border: none; }")
    v = QVBoxLayout(dlg)
    text = QTextBrowser()
    text.setHtml(MULTITOOL_GUIDE_HTML)
    v.addWidget(text)
    btn_close = QPushButton("Понятно!")
    btn_close.setFixedWidth(180)
    btn_close.clicked.connect(dlg.accept)
    btn_row = QHBoxLayout()
    btn_row.addStretch()
    btn_row.addWidget(btn_close)
    v.addLayout(btn_row)
    return dlg


def show_multitool_guide(parent):
    multitool_guide_dialog(parent).exec()


def show_guide(parent):
    dlg = QDialog(parent)
    dlg.setWindowTitle("Как тут всё работает")
    dlg.setMinimumWidth(680)
    dlg.setStyleSheet("QDialog { background-color: white; } QLabel { color: #111; font-size: 13px; }")

    main_v = QVBoxLayout(dlg)
    content_h = QHBoxLayout()
    content_h.setSpacing(20)

    # Первая фотка СЛЕВА
    lbl_img = QLabel()
    lbl_img.setPixmap(embedded.pixmap(embedded.EMBEDDED_GUIDE_IMG_B64))
    lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
    content_h.addWidget(lbl_img)

    guide_html = (
        "<h2 style='margin-bottom: 6px;'>Как пользоваться программой</h2>"
        "<p>Всё максимально просто: закидываешь сюда оригинал стрипа и текстовик с переводом "
        "(можно через кнопки сверху, а можно просто перетащить файлы мышкой прямо в окно).</p>"
        "<p><b>Сразу много стрипов:</b> «1. Стрип → Папка…» открывает всю папку, а один текстовик раздаёт "
        "переводы по датам: в файле перед переводом каждого стрипа строка с датой <code>1963-04-08</code>, "
        "а стрип называется <code>pe1963-04-08.png</code>. Стрипы переключаются в списке слева, "
        "«Файл → Сохранить всю Пачку» сохраняет всё разом.</p>"
        "<p><b>Как оформлять .txt файл:</b><br>"
        "— Каждая строка начинается с тире (<code>- Привет!</code>).<br>"
        "— Сначала все реплики по порядку: они встают в баблы и переносятся по слогам.<br>"
        "— Потом строка <code>Звуки:</code> и звуки по порядку (<code>- БАЦ!</code>): они встают на звуки, "
        "нарисованные на картинке, крупно и в одну строку. Звук стирается, только если для него есть строка.<br>"
        "— Даты стрипов и сноски через звёздочку <code>*</code> можешь не удалять, прога сама их пропустит.<br>"
        "— Прямые кавычки <code>\"</code> сами станут “лапками”, а <code>…</code> — тремя точками: "
        "в шрифте Peanuts by me этих знаков нет.</p>"
        "<p><b>Шрифты и вид букв:</b> всё ставится шрифтом <b>Peanuts by me</b>. Кликни на текст — и панель "
        "сверху меняет его целиком: шрифт, кегль, высоту <b>↕</b> и ширину <b>↔</b> букв, интервал <b>VA</b>, курсив. "
        "Чтобы поменять одно слово или букву, дважды кликни по тексту, выдели буквы мышкой и выбери на панели, "
        "что нужно, — как в Фотошопе. «—» в поле значит, что у выбранных букв значения разные. "
        "Жирность и изгиб — всегда у всего текста. Свои шрифты добавляются через меню <b>«Шрифты»</b> "
        "(или перетащи файл шрифта в окно).</p>"
        "<p><b>Если надо что-то подправить руками:</b><br>"
        "• Мышкой просто перетаскивай текст куда нужно, а точно — стрелками на клавиатуре (Shift+стрелка — "
        "сразу на 10 пикселей). Двойной клик по тексту — дописать или исправить буквы.<br>"
        "• <b>«Т Текст»</b> добавляет свой текст: протяни рамку — получится бокс такой ширины, просто кликни — "
        "бокс стандартной ширины. Клик по готовому тексту — править его, клик мимо или Esc — закончить. "
        "Пустой бокс исчезнет сам.<br>"
        "• Когда кликаешь на фразу, появляется рамка: тяни за <b>синий квадратик</b> сбоку, чтобы сузить или расширить столбик текста "
        "(длинные слова сами перенесутся по слогам), или за <b>зелёный квадратик</b> в углу, чтобы изменить размер шрифта.<br>"
        "• <b>Карандаш</b> закрашивает стрип белым или чёрным: включи его, выбери цвет и толщину и рисуй левой кнопкой мыши. "
        "Вернуться к тексту — кнопка <b>«Курсор»</b> или Esc. Правая кнопка мыши стирает белым всегда, даже без Карандаша.<br>"
        "• Если очистка задела рисунок или рамку, нажми <b>«Вернуть»</b>: всё стёртое подсветится розовым. "
        "Проведи левой кнопкой мыши по нужному месту — там появится оригинал. Вернул лишнее — сотри правой кнопкой.<br>"
        "• Если накосячил, жми <b>Ctrl+Z</b> (или кнопку «Отменить»), всё вернётся назад.</p>"
    )
    lbl_txt = QLabel(guide_html)
    lbl_txt.setWordWrap(True)
    lbl_txt.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
    content_h.addWidget(lbl_txt, stretch=1)

    main_v.addLayout(content_h)

    btn_close = QPushButton("Понятно!")
    btn_close.setFixedWidth(180)
    btn_close.clicked.connect(dlg.accept)
    btn_row = QHBoxLayout()
    btn_row.addStretch()
    btn_row.addWidget(btn_close)
    main_v.addLayout(btn_row)

    dlg.exec()


def show_about(parent):
    dlg = QDialog(parent)
    dlg.setWindowTitle("О нас — RUS PEANUTS")
    dlg.setMinimumWidth(640)
    dlg.setStyleSheet("QDialog { background-color: white; } QLabel { color: #111; font-size: 13px; }")

    main_v = QVBoxLayout(dlg)
    content_h = QHBoxLayout()
    content_h.setSpacing(20)

    about_html = (
        "<h2 style='margin-bottom: 6px;'>RUS PEANUTS!</h2>"
        f"<p>Версия {__version__}</p>"
        "<p>Эта прога сделана специально для нашего проекта, чтобы мы больше не тратили кучу времени "
        "на однообразную ручную чистку каждого бабла и подгонку каждой строчки в фотошопе.</p>"
        "<p><b>Наши площадки:</b><br>"
        "• Паблик ВК: <b>vk.com/ruspeanuts</b><br>"
        "• Сайт-архив: <b>ruspeanuts.com</b></p>"
        "<p>Делаем переводы с душой и любовью к Чарли Брауну, Снупи и всей компании!</p>"
    )
    lbl_txt = QLabel(about_html)
    lbl_txt.setWordWrap(True)
    lbl_txt.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    content_h.addWidget(lbl_txt, stretch=1)

    # Вторая фотка СПРАВА
    lbl_img = QLabel()
    lbl_img.setPixmap(embedded.pixmap(embedded.EMBEDDED_ABOUT_IMG_B64))
    lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
    content_h.addWidget(lbl_img)

    main_v.addLayout(content_h)

    btn_close = QPushButton("Закрыть")
    btn_close.setFixedWidth(140)
    btn_close.clicked.connect(dlg.accept)
    btn_row = QHBoxLayout()
    btn_row.addStretch()
    btn_row.addWidget(btn_close)
    main_v.addLayout(btn_row)

    dlg.exec()


def arch_dialog(parent, items) -> None:
    """Ползунок Изгиба для выделенных блоков; меняет их сразу, пока двигается."""
    dlg = QDialog(parent)
    dlg.setWindowTitle("Изгиб текста")
    dlg.setMinimumWidth(360)
    v = QVBoxLayout(dlg)

    init_val = items[0].block.arch
    lbl = QLabel(f"Сила изгиба: {init_val} (плюс — дуга вверх, минус — дуга вниз)")
    v.addWidget(lbl)

    slider = QSlider(Qt.Orientation.Horizontal)
    slider.setMinimum(-120)
    slider.setMaximum(120)
    slider.setValue(init_val)
    v.addWidget(slider)

    def on_val_change(val):
        lbl.setText(f"Сила изгиба: {val} (плюс — дуга вверх, минус — дуга вниз)")
        for item in items:
            item.block.set_arch(val)
            item.refresh()

    slider.valueChanged.connect(on_val_change)

    btns = QHBoxLayout()
    btn_reset = QPushButton("Сбросить (0)")
    btn_reset.clicked.connect(lambda: slider.setValue(0))
    btn_ok = QPushButton("Готово")
    btn_ok.clicked.connect(dlg.accept)
    btns.addWidget(btn_reset)
    btns.addStretch()
    btns.addWidget(btn_ok)
    v.addLayout(btns)

    dlg.exec()
