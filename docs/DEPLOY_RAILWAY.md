# Сервер для Android на Railway

APK ходит на один адрес: туда, где запущен этот сервер. На нём же работает ИИ-мастер,
поэтому ключ нейросети хранится только на сервере и в APK не попадает.

## 1. Проект и база
1. Зайди на railway.com и войди через GitHub.
2. Нажми **New Project → Deploy from GitHub repo** и выбери `Icecrown1/ai-trpg-telegram`.
3. В настройках сервиса (**Settings → Source**) укажи ветку **`deploy/railway`**. Пока PR не слиты, весь новый код лежит в ней. После слияния переключи на `main`.
4. В том же проекте нажми **+ Create → Database → PostgreSQL**.

Сборку Railway возьмёт из `railway.json` и `Dockerfile`. Он соберёт веб-клиент, поставит Python-зависимости и запустит uvicorn.

## 2. Переменные (сервис → Variables)
| Переменная | Значение |
|---|---|
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}`, ссылка на базу из шага 1 |
| `ANTHROPIC_API_KEY` | ключ Anthropic для ИИ-мастера |
| `AUTH_SECRET` | длинная случайная строка, после запуска не менять |
| `ALLOW_DEV_AUTH` | `0` |

Если мастер работает через OpenAI, добавь вместо ключа Anthropic две переменные: `GM_PROVIDER=openai` и `OPENAI_API_KEY`.

Строку для `AUTH_SECRET` можно получить так:
```
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

## 3. Адрес
Открой **Settings → Networking → Generate Domain**. Получится адрес вида `https://<имя>.up.railway.app`.

Проверь его в браузере:
- `/api/health` должен показать `"ok": true` и `"anthropic_key_set": true`;
- `/api/gm-check` должен показать `"ok": true` и короткий ответ мастера.

## 4. APK на этот адрес
1. В GitHub открой **Settings → Secrets and variables → Actions → Variables** и задай `TLK_API_BASE` равным адресу из шага 3.
2. Запусти **Actions → Android APK → Run workflow** с ветки `deploy/railway`.

Готовый APK будет в артефактах этого запуска.
