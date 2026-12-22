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
python -m pip install -r requirements.txt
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

В каталоге `backend/` с активным виртуальным окружением выполните

```sh
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

[Роли, мероприятия и запись через API](backend/README.md)

## Исходный проект

Бэкенд основан на [TonikX/consultation_service_backend](https://github.com/TonikX/consultation_service_backend/commit/540a968b82ec555c7921d7bc38714f523610bac3), ветка `dev`, коммит `540a968`. Сохранена [лицензия MIT исходного проекта](backend/LICENSE).
