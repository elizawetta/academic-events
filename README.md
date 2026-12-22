# Academic Events

Сервис для организации учебных мероприятий. Преподаватели публикуют мероприятия, студенты записываются на общее время или выбирают свободный слот. Если мест нет, студент может встать в лист ожидания.

## Структура репозитория

- [backend/](backend/) — API на Django и Django REST Framework, миграции PostgreSQL и тесты.
- [frontend/](frontend/) — каталог для клиентского приложения на React.
- [docs/](docs/) — каталог для общей документации.

## Запуск бэкенда

Понадобятся Python 3.13 и PostgreSQL с доступным расширением `btree_gist`. В PostgreSQL создайте базу `academic_events` и укажите параметры подключения в `backend/.env`. Для запуска тестов у роли PostgreSQL должно быть право создавать тестовую базу.

Из корня репозитория выполните команды для macOS или Linux.

```sh
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
python -c 'import secrets; print("SECRET_KEY=" + secrets.token_urlsafe(64))' >> .env
```

После настройки подключения в `.env` запустите миграции и сервер.

```sh
python manage.py migrate
python manage.py runserver
```

Откройте [Swagger](http://127.0.0.1:8000/swagger/) или [Django Admin](http://127.0.0.1:8000/admin/). Для доступа к админке создайте пользователя командой `python manage.py createsuperuser`.

## Проверки

[Backend CI](.github/workflows/backend-ci.yml) проверяет изменения бэкенда и самого workflow в PR в `main` и при обновлении `main`. Если PR меняет только фронтенд или Markdown, шаги с Django и PostgreSQL пропускаются. Полный запуск вручную доступен в GitHub Actions.

Для разработки используйте `requirements-dev.txt`. Он включает зависимости приложения из `requirements.txt`, Black, Ruff и типы для библиотек. В каталоге `backend/` с активным виртуальным окружением выполните

```sh
python -m black --check --diff .
python -m ruff check .
python -m pip check
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test --noinput
```

В CI перед тестами дополнительно выполняется `python manage.py migrate --noinput` на пустой PostgreSQL 18. Black и Ruff пропускают сгенерированные миграции. Для исправления импортов и форматирования выполните `python -m ruff check --fix .`, затем `python -m black .`.

CI-08 измеряет покрытие строк приложения `main` без тестов и миграций. Порог — 90%. Таблица с непокрытыми строками доступна в сводке запуска GitHub Actions.

[Security](.github/workflows/backend-security.yml) запускается для всех PR в `main` при открытии, повторном открытии и обновлении ветки, после каждого push в `main`, по понедельникам в 06:17 UTC и вручную.

- CI-09 устанавливает зависимости бэкенда и разработки в отдельное окружение. Затем pip-audit проверяет полный список установленных версий из `pip freeze`, включая транзитивные зависимости. Инструмент аудита находится вне проверяемого окружения.
- В CI-10 Gitleaks проверяет всю историю, достижимую из проверяемого коммита, включая код фронтенда и документацию. Секреты в выводе скрыты.

[Роли, мероприятия и запись через API](backend/README.md)

## Исходный проект

Бэкенд основан на [TonikX/consultation_service_backend](https://github.com/TonikX/consultation_service_backend/commit/540a968b82ec555c7921d7bc38714f523610bac3), ветка `dev`, коммит `540a968`. Сохранена [лицензия MIT исходного проекта](backend/LICENSE).
