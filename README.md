# THE LAST KING — текстовая экстракшн-RPG

*Рабочее название до переименования — «Кар-Морд». Кар-Морд остаётся названием первого подземелья.*

Ты наследник павшего короля. Город лежит в руинах, вокруг три подземелья (шахта Кар-Морд,
Прелый Лес и Обитель Святого Пепла). Ты посылаешь вниз смертных искателей: они выносят ресурсы,
а из ресурсов город отстраивается заново. Гейм-мастер — нейросеть (Claude или OpenAI), броски
кубиков делает честный серверный RNG, оформление — оранжевый фосфорный CRT-терминал.

**Петля:** город → выбрать искателя и соратников → забег в подземелье → выйти через спот
эвакуации с рюкзаком (или погибнуть и потерять всё) → переработка и стройка в городе → снова вниз.

**Сейчас в игре:** 7 классов × 3 расы, 3 подземелья с боссами, бестиарий с КД, инициатива и
очередь боя, снаряжение по слотам с износом, рюкзак со стопками, 12 сырьевых и 5 крафтовых
ресурсов, 4 здания города (таверна, кузница, башня мага, тронный зал), соратники с преданностью,
артефакты сокровищниц, таланты, очко судьбы, скриптованный пролог. Платформа сейчас —
Telegram Mini App. Дорожная карта и Android-версия — в [docs/GAME_DESIGN.md](docs/GAME_DESIGN.md).

## Стек

- **Фронт:** React + Vite, Telegram WebApp SDK (через `telegram-web-app.js`), CSS-ретро CRT
- **Бэк:** Python FastAPI, Claude API (tool use `roll_dice`, prompt caching, rolling summary)
- **БД:** SQLite локально → PostgreSQL на Replit одной переменной `DATABASE_URL`

## Структура

```
server/          FastAPI-бэкенд (источник истины по state)
  game/rules.py    расы, классы, генерация персонажа
  game/state.py    применение state_delta (модель предлагает — сервер решает)
  game/prompts.py  системный промпт + библия мира (в prompt cache)
  game/master.py   вызов Claude, tool loop с кубиками, суммаризация
  telegram_auth.py валидация initData (HMAC)
web/             React-фронт (оранжевый CRT-терминал)
start.sh         сборка фронта + запуск uvicorn (используется Replit)
```

## Запуск на Replit

1. **Import from GitHub** → этот репозиторий. Конфиг `.replit` уже на месте.
2. Вкладка **Secrets** → добавить:
   - `ANTHROPIC_API_KEY` — ключ из console.anthropic.com
   - `TELEGRAM_BOT_TOKEN` — токен бота из @BotFather
   - (для PostgreSQL) создать Replit PostgreSQL — `DATABASE_URL` появится сам;
     без него всё работает на SQLite.
3. **Run.** Первый запуск соберёт фронт (~1 мин).
4. В @BotFather: `/newapp` или `/setmenubutton` → указать URL реплита
   (`https://<название>.<юзер>.repl.co`). Открыть Mini App из бота.

## Локальная разработка

```bash
# бэкенд
pip install -r server/requirements.txt
ALLOW_DEV_AUTH=1 ANTHROPIC_API_KEY=sk-ant-... uvicorn server.main:app --reload

# фронт (отдельный терминал; /api проксируется на :8000)
cd web && npm install && npm run dev
```

`ALLOW_DEV_AUTH=1` позволяет тестировать в обычном браузере без Telegram —
никогда не включать в проде.

## Android-приложение

Тот же клиент, упакованный Capacitor (`web/android`). Сервер не меняется: приложение ходит
в него по абсолютному адресу.

- **Готовый APK:** GitHub → Actions → «Android APK» → последний запуск → Artifacts.
  Сборка идёт сама на каждый пуш в `main`, затрагивающий `web/`, и вручную (Run workflow).
- **Адрес сервера:** переменная репозитория `TLK_API_BASE` (Settings → Secrets and
  variables → Actions → Variables). По умолчанию `https://kar-mord.replit.app`.
- **Локально** (нужны JDK 21 и Android Studio):
  ```bash
  cd web
  VITE_API_BASE=https://kar-mord.replit.app npm run build
  npx cap sync android
  npx cap open android      # или: cd android && ./gradlew assembleDebug
  ```
- Иконка и заставка: `python tools/android_icons.py` (нужен Pillow).

## Экономика хода

Дефолт — Haiku 4.5, статичный системный промпт и библия мира лежат в prompt cache
(−90% input), история сжимается rolling summary каждые 12 ходов, контекст — последние
10 ходов. Расчётная себестоимость ~0.5¢/ход; лимит free-tier — 30 ходов/день
(`FREE_TURNS_PER_DAY`).

## Дорожная карта

Этап 1 (MVP): +2 сеттинга, Telegram Stars (Free/Standard $5), рефералка, портреты героев
(gpt-image-1-mini, только ключевые сцены). Этап 2: мультиплеер по ссылке, лидерборды,
шаринг «карточек момента», Premium на Sonnet. Подробности — в концепт-документе проекта.
