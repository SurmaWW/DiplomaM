from app.catalog.legacy_demo import PREVIOUS_VIDEO_COPY
from app.catalog.repository import normalize_search
from app.catalog.schema import AccessTier, Genre, Video
from app.database import Connection


GENRES: dict[str, Genre] = {
    "documentary": {"slug": "documentary", "name": "Документальне кіно"},
    "drama": {"slug": "drama", "name": "Драма"},
    "sci-fi": {"slug": "sci-fi", "name": "Наукова фантастика"},
    "adventure": {"slug": "adventure", "name": "Пригоди"},
    "mystery": {"slug": "mystery", "name": "Детектив"},
    "comedy": {"slug": "comedy", "name": "Комедія"},
    "thriller": {"slug": "thriller", "name": "Трилер"},
    "history": {"slug": "history", "name": "Історичне кіно"},
    "animation": {"slug": "animation", "name": "Анімація"},
}

def demo_video(
    slug: str, title: str, description: str, year: int, minutes: int, tier: AccessTier, *genres: str
) -> Video:
    return {
        "slug": slug,
        "title": title,
        "description": description,
        "release_year": year,
        "duration_seconds": minutes * 60,
        "access_tier": tier,
        "genres": [GENRES[genre] for genre in genres],
    }


VIDEOS: tuple[Video, ...] = (
    {
        "slug": "misto-na-vodi",
        "title": "Місто на воді",
        "description": "Після повені місту обіцяють нову набережну з кав’ярнями й оглядовим майданчиком. Рибалки, продавчиня квітів і власник старого човна водять знімальну групу своїм берегом і показують, чого бракує на кресленнях.",
        "release_year": 2026,
        "duration_seconds": 2_820,
        "access_tier": "free",
        "genres": [GENRES["documentary"]],
    },
    {
        "slug": "orbyta",
        "title": "Орбіта",
        "description": "За годину до повернення на Землю екіпаж ловить сигнал із супутника, який давно вважали знищеним. У записі звучить голос бортінженерки й прохання відкласти посадку до завтра.",
        "release_year": 2026,
        "duration_seconds": 5_760,
        "access_tier": "premium",
        "genres": [GENRES["sci-fi"], GENRES["mystery"]],
    },
    {
        "slug": "atlas-vitru",
        "title": "Атлас вітру",
        "description": "Двоє братів ідуть Карпатами зі щоденником діда, який колись працював на метеостанції. На кожному перевалі вони вмикають його старі записи й шукають людей, чиї голоси на них збереглися.",
        "release_year": 2025,
        "duration_seconds": 4_680,
        "access_tier": "basic",
        "genres": [GENRES["adventure"], GENRES["documentary"]],
    },
    {
        "slug": "nichna-zmina",
        "title": "Дзвінок о 03:17",
        "description": "Нічний диспетчер приймає виклик із готелю, зачиненого вже дванадцять років. Замість адреси жінка називає номер кімнати й залишає слухавку знятою. На тлі він упізнає голос свого батька.",
        "release_year": 2025,
        "duration_seconds": 4_380,
        "access_tier": "basic",
        "genres": [GENRES["mystery"], GENRES["drama"]],
    },
    {
        "slug": "pamiat-riky",
        "title": "Пам’ять ріки",
        "description": "Під час посухи з водосховища виринає дорога до затопленого села. Троє колишніх мешканців беруть сімейні фотографії та йдуть шукати місце, де колись стояла їхня школа.",
        "release_year": 2025,
        "duration_seconds": 3_120,
        "access_tier": "free",
        "genres": [GENRES["documentary"], GENRES["drama"]],
    },
    {
        "slug": "ostannia-stantsiia",
        "title": "Станція за межею",
        "description": "Інженерка прилітає полагодити маяк на дослідницькій станції. Команда готується до евакуації за її власним наказом, записаним за три години до того, як вона сюди прибула.",
        "release_year": 2024,
        "duration_seconds": 6_000,
        "access_tier": "premium",
        "genres": [GENRES["sci-fi"], GENRES["adventure"]],
    },
    {
        "slug": "maisternia-tyshi",
        "title": "Остання платівка",
        "description": "У скрипковій майстерні знаходять конверт із фотографією оркестру й адресою студії. Сім’я приносить туди стару платівку, щоб почути, як звучала скрипка їхнього діда.",
        "release_year": 2023,
        "duration_seconds": 2_520,
        "access_tier": "free",
        "genres": [GENRES["documentary"]],
    },
    {
        "slug": "tepli-vikna",
        "title": "Кімната для всіх",
        "description": "Після смерті консьєржки сусіди знаходять у неї ключі від кімнати, де колись святкували всією багатоповерхівкою. До продажу приміщення лишається тиждень, а в старій шафі досі лежать чужі речі.",
        "release_year": 2023,
        "duration_seconds": 4_920,
        "access_tier": "basic",
        "genres": [GENRES["drama"]],
    },
    demo_video(
        "u-subotu-pokaz", "Останній ряд",
        "Кіномеханік повертається до кінотеатру, де п’ятнадцять років тому сам вимкнув проєктор. Тепер він разом із місцевими волонтерами готує показ домашніх фільмів, які принесуть глядачі.",
        2025, 48, "free", "documentary", "history",
    ),
    demo_video(
        "desiat-khvylyn-do-poizda", "До весілля не запізнитись",
        "Подруга нареченої сідає в потяг і розуміє, що обручки залишилися в таксі. До відправлення десять хвилин, а єдина підказка про водія — його розповідь про борщ у вокзальному буфеті.",
        2025, 27, "free", "comedy",
    ),
    demo_video(
        "po-toi-bik-damby", "Дністер після повені",
        "Гідрологиня їде берегом Дністра з картою минулорічної повені. У кількох селах вона просить мешканців показати, де стояла вода, й наносить їхні позначки на карту.",
        2024, 51, "free", "documentary", "adventure",
    ),
    demo_video(
        "pes-i-tramvai", "Квиток для Бублика",
        "Бублик чекає на господаря біля трамвайного депо. Одного ранку трамвай вирушає в об’їзд, і пес стрибає в салон, певний, що впорається з пересадками сам.",
        2024, 18, "free", "animation", "adventure",
    ),
    demo_video(
        "za-pultom", "На хвилі 96,4",
        "У день, коли маленька радіостанція передає ефір новій команді, звукорежисер ставить записи з її першого тижня. Старі слухачі телефонують у студію й упізнають себе в архівних дзвінках.",
        2023, 35, "free", "documentary",
    ),
    demo_video(
        "svitlo-v-zali", "Під кришкою піаніно",
        "Тарас повертається додому на випускний концерт сестри й погоджується їй акомпанувати. Серед нот він знаходить пісню, яку вони в дитинстві грали разом, і згадує, чому тоді перестав ходити на репетиції.",
        2023, 34, "free", "drama",
    ),
    demo_video(
        "visim-kilometriv", "Шкільний автобус № 4",
        "Щоранку шкільний автобус об’їжджає три села. Коли ремонт мосту відрізає останню зупинку, водійка з батьками шукає зимову дорогу, якою можна забирати дітей.",
        2022, 42, "free", "documentary",
    ),
    demo_video(
        "khlib-na-ranku", "Хліб до світанку",
        "Пекар лишає за старшого племінника й уперше за кілька років їде у відпустку. Увечері хлопець знаходить у зошиті замовлення на сто буханців і розуміє, що вже віддав сусідам майже всю закваску.",
        2022, 39, "free", "comedy", "drama",
    ),
    demo_video(
        "zminnyi-hrafik", "До ранкового обходу",
        "Медсестра переводить батька до своєї лікарні й обіцяє бути поруч у день операції. Напередодні її просять вийти на нічну зміну, а батько наполягає, що відвезе себе сам.",
        2025, 89, "basic", "drama",
    ),
    demo_video(
        "lyst-bez-adresy", "Доставити через двадцять років",
        "Поштова працівниця дістає з-під старої шафи нерозпечатаний лист 1998 року. Вулицю на конверті давно перейменували, а прізвище адресата вона щодня бачить на дверях власної квартири.",
        2025, 84, "basic", "mystery", "drama",
    ),
    demo_video(
        "povnyi-vahon", "Репетиція в шостому вагоні",
        "Дві аматорські трупи їдуть на один фестиваль із тією самою виставою. Після плутанини з валізами вони лишаються з одним комплектом костюмів і вирішують за ніч відрепетирувати спільну версію.",
        2024, 93, "basic", "comedy",
    ),
    demo_video(
        "snih-na-marshruti", "Перевал до світанку",
        "Сніг відрізає туристам шлях із гірського притулку. Єдина людина, яка знає стару стежку до села, відмовляється спускатися: вона чекає на двох мандрівників, яких група зустріла напередодні.",
        2024, 97, "basic", "adventure", "drama",
    ),
    demo_video(
        "dvokhvylynna-pauza", "Дві хвилини в ефірі",
        "У 1963 році молоду редакторку відряджають записати урочисте закриття залізничної гілки. Перед ефіром робітники депо передають їй власний запис і просять поставити його замість підготовленої промови.",
        2023, 87, "basic", "history", "drama",
    ),
    demo_video(
        "robot-iz-horyshcha", "Робот на канікулах",
        "Софія лагодить робота, знайденого на горищі, й випадково вмикає його режим няньки. Тепер він наполягає, що має відвести її до школи, якої в місті давно немає.",
        2023, 46, "basic", "animation", "sci-fi",
    ),
    demo_video(
        "tretia-kasa", "Відкрийте третю касу",
        "Коли в суботу зупиняються всі термінали, нова касирка відкриває одну касу для готівки. Покупці в черзі заводять спільну скарбничку для тих, кому бракує дрібних, і випадково призначають себе господарями магазину.",
        2022, 78, "basic", "comedy", "drama",
    ),
    demo_video(
        "misiats-nad-karierom", "Тунель під кар’єром",
        "Репортер приїжджає зняти сюжет про закриття кар’єру й помічає прохід, якого немає на плані. Наступного ранку він застає будівельників, які готуються залити його бетоном.",
        2022, 101, "basic", "mystery", "thriller",
    ),
    demo_video(
        "zakrytyi-efir", "Зникло з ефіру",
        "Монтажерка бачить на прямій трансляції чоловіка, якого в місті вважають зниклим. До ранкового випуску цей фрагмент вирізають навіть з архіву, а єдина копія лишається на телевізорі глядача, який записує кожен ефір.",
        2025, 105, "premium", "thriller", "mystery",
    ),
    demo_video(
        "kreslennia-dlia-mostu", "Доки тримається міст",
        "У 1927 році інженерка приїжджає відбудувати переправу після повені. На двох берегах уже почали споруджувати власні мости, і тепер їй треба переконати обидві громади звести один спільний.",
        2025, 108, "premium", "history", "drama",
    ),
    demo_video(
        "vulytsia-bez-svitla", "Відключення за планом",
        "Коли розумна електромережа знеструмлює одну вулицю, черговий інженер їде туди перевірити, чи все гаразд у його матері. На місці ліхтарі горять, сусіди вечеряють, а на карті диспетчерської цієї вулиці вже немає.",
        2024, 112, "premium", "sci-fi", "thriller",
    ),
    demo_video(
        "chetvertyi-mist", "За четвертим мостом",
        "Слідча впізнає машину з давньої справи на знімку дорожньої камери. Через кілька хвилин вона з’являється на іншому мосту, але вже з іншим водієм і без заднього сидіння.",
        2024, 103, "premium", "mystery", "thriller",
    ),
    demo_video(
        "kvytok-do-prychalu", "Пором до ранку",
        "Марко сідає на останній пором, щоб відвезти бабусі окуляри. Коли річку накриває туман, капітанка просить його стежити за вогнями на березі, а з туману починають відповідати інші пороми.",
        2023, 72, "premium", "animation", "adventure",
    ),
    demo_video(
        "druha-kopiia", "Виправлені спогади",
        "Технік знаходить два записи одного дня в архіві цифрової пам’яті. В одному він бачить себе в поїзді, на який тоді, за його спогадами, так і не встиг сісти.",
        2023, 99, "premium", "sci-fi", "mystery",
    ),
    demo_video(
        "shist-kliuchiv", "Квартира на шістьох",
        "Рієлторка призначає перегляд квартири й випадково запрошує на ту саму годину шістьох родичів власниці. У кожного ключ і своя версія заповіту, а покупець уже підіймається сходами.",
        2022, 91, "premium", "comedy",
    ),
    demo_video(
        "mezhova-vysota", "Слідами старого маршруту",
        "Гірські рятувальники повертаються на маршрут давньої пошукової операції. Біля кожного привалу вони звіряють нову карту з польовим журналом і показують, як за ці роки змінилася їхня робота.",
        2022, 68, "premium", "adventure", "documentary",
    ),
)

# Text from the first eight demo entries, still present in some databases.
ORIGINAL_DESCRIPTIONS = {
    "misto-na-vodi": "Команда архітекторів відновлює набережну невеликого міста разом із його мешканцями.",
    "orbyta": "Екіпаж дослідницької станції ловить сигнал, якого немає в жодному каталозі.",
    "atlas-vitru": "Двоє мандрівників складають карту гірських перевалів за нотатками з давнього щоденника.",
    "nichna-zmina": "Черговий диспетчер знаходить у записах дзвінків підказку до старої справи.",
    "pamiat-riky": "Сімейні світлини допомагають відтворити історію поселення, яке зникло з карти.",
    "ostannia-stantsiia": "Інженерка прибуває на віддалену станцію, де кожен годинник показує інший час.",
    "maisternia-tyshi": "Майстриня відновлює старі музичні інструменти й записує історії їхніх власників.",
    "tepli-vikna": "Мешканці одного будинку намагаються зберегти місце, де звикли зустрічатися.",
}

DEMO_CLIPS_BY_TIER = {"free": "demo.mp4", "basic": "basic.mp4", "premium": "premium.mp4"}
DEMO_CLIPS = {video["slug"]: DEMO_CLIPS_BY_TIER[video["access_tier"]] for video in VIDEOS}
# Video-stream average bitrates in bits per second, measured with ffprobe.
DEMO_CLIP_BITRATES = {"demo.mp4": 388744, "basic.mp4": 6077, "premium.mp4": 377805}


def seed_demo_catalog(connection: Connection) -> None:
    for genre in GENRES.values():
        connection.execute(
            "INSERT INTO genres (slug, name) VALUES ($1, $2) ON CONFLICT (slug) DO NOTHING",
            (genre["slug"], genre["name"]),
        )

    for video in VIDEOS:
        search_text = normalize_search(f"{video['title']} {video['description']}")
        inserted = connection.execute(
            """
            INSERT INTO videos (
                slug, title, description, release_year, duration_seconds, access_tier, search_text
            ) VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (slug) DO NOTHING RETURNING slug
            """,
            (
                video["slug"], video["title"], video["description"], video["release_year"],
                video["duration_seconds"], video["access_tier"],
                search_text,
            ),
        ).fetchone()
        if inserted:
            for genre in video["genres"]:
                connection.execute(
                    "INSERT INTO video_genres (video_slug, genre_slug) VALUES ($1, $2)",
                    (video["slug"], genre["slug"]),
                )
        elif video["slug"] in PREVIOUS_VIDEO_COPY:
            old_title, old_description = PREVIOUS_VIDEO_COPY[video["slug"]]
            first_description = ORIGINAL_DESCRIPTIONS.get(video["slug"], old_description)
            connection.execute(
                """
                UPDATE videos SET title = $1, description = $2, search_text = $3
                WHERE slug = $4 AND title = $5 AND description IN ($6, $7)
                    AND (title <> $1 OR description <> $2 OR search_text <> $3)
                """,
                (
                    video["title"], video["description"], search_text, video["slug"],
                    old_title, old_description, first_description,
                ),
            )
