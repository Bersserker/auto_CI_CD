# Кредитный скоринг: отчёт по MLOps-проекту

Итоговый проект по дисциплине «Автоматизация процессов доставки и развертывания моделей машинного обучения». Цель — подготовить модель оценки вероятности дефолта к эксплуатации и автоматизировать её доставку, мониторинг и переобучение.

Датасет: **Default of Credit Card Clients**, загрузка через KaggleHub. API получает характеристики клиента и возвращает класс и вероятность дефолта. Основа проекта — подготовка данных, классические модели, DVC и MLflow из предыдущего курса.

## Этап 1. Подготовка модели к промышленной эксплуатации

### 1.1. Конвертация в ONNX

- **Новая нейросеть.** Обучена [PyTorch MLP](src/neural/neural_network.py) со скрытыми слоями 128/64, BatchNorm, ReLU и Dropout 0,3/0,2. Перед обучением признаки масштабируются StandardScaler, обученным только на train-выборке.
- **Экспорт.** Был написан [Скрипт конвертации](src/neural/export_onnx.py) , который сохраняет модель в `models/credit_default_model.onnx`; для инференса используется ONNX Runtime.
- **Сравнение на CPU.** При одном логическом CPU, batch=1 и одном клиенте p50 уменьшился с **0,208 мс (PyTorch)** до **0,112 мс (ONNX FP32)**, пропускная способность выросла с **4574 до 8033 запросов/с**. Замеры включают масштабирование и инференс, без HTTP и сети.
- **Валидация.** [validate_onnx.py](src/neural/validate_onnx.py) проверяет граф ONNX, форму и диапазон выхода, совпадение вероятностей с PyTorch на всей test-выборке и при batch=1. Допуски: `rtol=1e-5`, `atol=1e-6`; при расхождении скрипт завершается с ошибкой.

### 1.2. Оптимизация модели

- **Квантизация.** Была применена  [динамическая квантизация INT8](src/neural/quantize_onnx.py). Размер ONNX уменьшился с **61 453 до 22 202 байт (−63,9%)**; результат сохранён в `models/credit_default_model_quant_dyn.onnx`.
- **Качество и скорость.** На одинаковых 6000 тестовых объектах ROC-AUC изменился с **0,773949 до 0,772931**, F1 — с **0,521030 до 0,513539**, accuracy — с **0,745667 до 0,739500**. Падение каждой метрики укладывается в порог 0,01; [отчёт](reports/quantization.json) сохранён. В CPU-профиле выше p50 INT8 составил **0,122 мс** против **0,112 мс** FP32: уменьшение размера не дало ускорения в этом режиме.

### 1.3. Производительность

- **Нагрузочные тесты CPU/GPU.** Выполнены локальные прогоны на Ryzen 7 5800H и RTX 3060 Laptop GPU: CPU-профили 1/2/4 логических CPU, batch 1/32/256, 1/4 клиента. Измерены p50/p95/p99, throughput, CPU, RAM и ресурсы GPU; каждый режим повторён три раза после прогрева. Это профили одного хоста, тестирование разных облачных инстансов не выполнялось. Чистый GPU-инференс INT8 не подтверждён из-за CPU fallback.
- **Ресурсы для production.** Для предварительной цели 1000 запросов/с и p95 ≤ 10 мс рекомендуется стартовая конфигурация: **ONNX INT8, 1 CPU, 1 процесс, 1 поток инференса, 512 MiB RAM**, профиль с четырьмя клиентами. В нём минимальный throughput повторов — **7392 запросов/с**, худший p95 — **0,164 мс**. Для отказоустойчивости предусмотрены минимум две реплики.
- **Benchmark-отчёт.** [benchmark.md](reports/benchmark/benchmark.md) содержит методику, оборудование, сравнение моделей и обоснование ресурсов; [benchmark.json](reports/benchmark/benchmark.json) — результаты повторов и параметры. Воспроизведение: `make train-nn`, затем `make benchmark-nn` или `make benchmark-nn-gpu` для совместимого NVIDIA/CUDA-окружения.

## Этап 2. Cloud Infrastructure as Code

### 2.1. Terraform-конфигурация

```text
infrastructure/
├── modules/                 # Переиспользуемые компоненты инфраструктуры
│   ├── network/             # Облачная сеть и подсети
│   ├── kubernetes/          # Kubernetes-кластер и его узлы
│   ├── storage/             # Хранилище артефактов
│   ├── monitoring/          # Облачные логи и дашборд
│   └── compute/             # Дополнительная виртуальная машина
│
├── environments/            # Конфигурации конкретных окружений
│   ├── staging/             # Тестовое окружение
│   │   └── tests/           # Mock-тесты конфигурации
│   └── production/          # Рабочее окружение
│       └── tests/           # Mock-тесты конфигурации
│
├── bootstrap/               # Первичная настройка хранилища Terraform state
│   └── tests/               # Проверка конфигурации state-бакета
│
├── scripts/                 # Скрипты проверки и настройки
├── kubernetes/              # В том числе сетевые политики Kubernetes
├── README.txt               # Инструкция по этапу
└── verification.txt         # Протокол локальных проверок
```

| Файл | Что содержит |
|---|---|
| `main.tf` | Описание ресурсов или подключение модулей. В Kubernetes-модуле ресурсы разделены на несколько тематических `.tf`-файлов. |
| `variables.tf` | Входные параметры и правила их проверки. |
| `outputs.tf` | Выходные значения: ID сети, кластера, имя бакета и другие результаты. |
| `providers.tf` | Настройку подключения к облачному провайдеру. |
| `versions.tf` | Ограничения версий Terraform и провайдеров. |
| `backend.tf` | Настройку хранения Terraform state. |
| `terraform.tfvars.example` | Пример значений параметров. |
| `backend.hcl.example` | Пример параметров подключения к хранилищу state. |
| `tests/*.tftest.hcl` | Проверки с имитацией облачного провайдера, без создания ресурсов. |

**Для какой облачной платформы создана конфигурация?**

Выбран **Yandex Cloud**. Подготовлены независимые Terraform-конфигурации [staging](infrastructure/environments/staging) и [production](infrastructure/environments/production), описывающие сеть, кластер, хранилище и мониторинг. Выбор позволяет использовать Managed Kubernetes, GPU-узлы и S3-совместимое хранилище в рамках одного провайдера.

**Как реализована модульная структура VPC, Kubernetes, Storage и Monitoring?**

Инфраструктура разделена на модули: [network](infrastructure/modules/network) создаёт VPC, подсети и security group учебной VM; [kubernetes](infrastructure/modules/kubernetes) — региональный кластер, node groups и их security group; [storage](infrastructure/modules/storage) — приватный бакет артефактов с версионированием; [monitoring](infrastructure/modules/monitoring) — Cloud Logging и дашборд ресурсов. Окружения подключают эти модули со своими параметрами.

**Как настроен remote state в Object Storage?**

Подготовлены [bootstrap](infrastructure/bootstrap) для создания state-бакета и S3 backend с endpoint `https://storage.yandexcloud.net`. Состояния разделены ключами `staging/terraform.tfstate` и `production/terraform.tfstate`; имя бакета задаётся через `backend.hcl`, ключи доступа — через переменные окружения. Распределённая блокировка не настроена, поэтому операции одного окружения требуют внешней сериализации. Работа backend в облаке пока не проверена.

### 2.2. Kubernetes-кластер

**Как автоматизировано создание Managed Kubernetes?**

[Модуль Kubernetes](infrastructure/modules/kubernetes) описывает региональный master в трёх зонах, сервисные аккаунты, права, шифрование KMS и группы узлов. После подготовки доступа и bootstrap кластер создаётся через `terraform plan` и `terraform apply`; версия Kubernetes передаётся параметром. Конфигурации прошли локальные проверки, облачный `apply` не выполнялся.

**Какие node groups предусмотрены для CPU и GPU?**

CPU-узлы описаны на платформе `standard-v3` с **2 vCPU и 4 GiB RAM**, GPU-узлы — `gpu-standard-v2` с **8 vCPU, 48 GiB RAM и одной V100**. В staging заданы диапазоны 1–3 CPU-узла и 1–2 GPU-узла; в production — CPU-группы в трёх зонах по 1–4 узла и GPU-группа на 1–2 узла. Метки `workload=cpu/gpu` и GPU taint позволяют раздельно размещать задачи. Доступность GPU и квоты требуют проверки перед развертыванием.

**Как реализованы сетевые политики и security groups?**

В кластере выбран **Calico**. Подготовлены NetworkPolicy с запретом входящего и исходящего трафика по умолчанию и точечными разрешениями для DNS, frontend/backend, ingress, мониторинга и HTTPS-доступа backend. Security groups разрешают взаимодействие компонентов кластера и проверки балансировщика; доступ к API ограничивается заданными CIDR, API по умолчанию приватный. Локальные `terraform validate` и **14 mock-тестов** прошли; проверка облачной сети не выполнялась. Порядок применения и проверки описан в [инструкции](infrastructure/README.txt).

## Этап 3. Контейнеризация и оркестрация

### 3.1. Оптимизация Docker-образов

**Как реализованы многостадийные сборки компонентов?**

Для backend и frontend выделены стадии `builder` и `runtime`: зависимости устанавливаются при сборке, затем готовое виртуальное окружение переносится в образ запуска вместе с нужными исходниками. Используется база `python:3.13-slim`; инструменты сборки и кеши пакетов не переносятся в runtime. Контейнеры работают от непривилегированного пользователя.

**Созданы ли отдельные образы для frontend и backend?**

Да. [Dockerfile backend](Dockerfile) упаковывает FastAPI и ML-зависимости, сервис слушает порт **8000**. [Dockerfile frontend](src/frontend/Dockerfile) содержит Streamlit и клиент API, интерфейс доступен на порту **8501**. Компоненты собираются и запускаются раздельно; frontend получает адрес backend через `API_BASE_URL`.

**Как DVC интегрирован в Docker-образ?**

В backend установлена зависимость `dvc[s3]`, включены `dvc.yaml`, `dvc.lock` и настройки remote. При `DVC_PULL=1` [entrypoint](docker/backend-entrypoint.py) скачивает нужные артефакты перед запуском API; при ошибке загрузки API не запускается. В базовом Kubernetes-развертывании так загружается классическая модель `models/best_model.joblib` по версии из `dvc.lock`. Данные и классическая модель отслеживаются DVC; исходный комплект NN пока не включён в DVC-пайплайн.

### 3.2. Kubernetes-манифесты

**Как реализован Deployment со стратегией rolling update?**

Для backend и frontend подготовлены Deployment с двумя репликами в базовой конфигурации и стратегией **RollingUpdate**: `maxSurge=1`, `maxUnavailable=0`. Readiness-пробы допускают к трафику только готовые pod; у backend `/ready` проверяет загрузку модели, `/live` — процесс API. В локальном kind проверены обновление под трафиком и сохранение доступных старых реплик при неготовой новой версии. [Манифесты](infrastructure/kubernetes/base) и [протокол](infrastructure/kubernetes/verification.txt).

**Как ConfigMaps и Secrets управляют конфигурацией?**

[ConfigMaps](infrastructure/kubernetes/base/configmaps.yaml) задают DVC remote, S3 endpoint, регион, число потоков и адрес API для frontend. Ключи Object Storage backend получает из Secret `s3-credentials`; Secret создаётся отдельно [скриптом](scripts/create_kubernetes_secret.py), значения ключей не записываются в манифесты. Frontend не получает доступ к S3-ключам.

**Как Service и Ingress обеспечивают доступ к API?**

[Service](infrastructure/kubernetes/base/services.yaml) предоставляют внутренние адреса backend на порту **8000** и frontend на **8501**. Локальный [Ingress](infrastructure/kubernetes/base/ingress.yaml) с Traefik для хоста `credit.local` направляет `/predict` и `/health` в backend, остальные пути — во frontend. Запросы через Ingress проверены в kind; для облачных окружений необходимо задать свои образы, домен и TLS-параметры согласно [инструкции](infrastructure/kubernetes/README.txt).

## Этап 4. Дополненный CI/CD-пайплайн

### 4.1. Расширение GitHub Actions

| Этап| Реализация |
|---|---|
| Запуск после тестов и линтера | [ci-cd.yml](.github/workflows/ci-cd.yml:12): сначала `quality`, затем `build` |
| `docker build` | [build-and-test.yml](.github/workflows/build-and-test.yml:35), задача `images`: отдельно собираются **backend** и **frontend** |
| `docker push` | Там же: после проверки Trivy образы публикуются в **GitHub Container Registry — `ghcr.io`** |
| `needs: build-and-push-docker` | Задача `staging` имеет `needs: build`, а `production` — `needs: staging` |
| Доступ через kubeconfig | [_deploy.yml](.github/workflows/_deploy.yml:69): используется секрет **`KUBECONFIG_B64`** |
| Применение конфигурации Kubernetes | Workflow вызывает [istio_delivery.py](scripts/ci/istio_delivery.py), который управляет развёртыванием |
| `kubectl rollout status` | [istio_delivery.py](scripts/ci/istio_delivery.py:89): ожидание готовности Deployment с таймаутом **15 минут** |

**Как реализован multi-stage pipeline build → test → deploy → monitor?**

В [GitHub Actions](.github/workflows/ci-cd.yml) связаны проверки качества, тесты, сборка образов, security scanning, доставка и контроль релиза. Сборка допускается после успешных проверок; артефакт `release.json` фиксирует Git SHA, CI run ID и digest обоих образов. После доставки проверяются доступность, ответы API/frontend и задержки.

**Какие проверки безопасности и уязвимостей добавлены?**

Настроены Trivy secret scanning и проверка Docker-образов на уязвимости **HIGH/CRITICAL с доступными исправлениями**. Образы публикуются в GHCR только из основной ветки; PR не получает доступ к credentials кластера. Конфигурации проверок находятся в [code-quality.yml](.github/workflows/code-quality.yml) и [build-and-test.yml](.github/workflows/build-and-test.yml).

**Как настроено автоматическое развертывание в staging/production?**

Подготовлена цепочка staging → production: в production передаются те же image digest, а допуск требует подтверждения успешного staging для этого релиза. Доставка включается через `CLOUD_DEPLOY_ENABLED` после настройки GitHub Environments, доступа к кластеру, DNS/TLS и DVC remote. Выполнение workflows и облачная доставка не подтверждены; порядок настройки приведён в [инструкции CI/CD](.github/CI-CD.md).

### 4.2. Стратегии развертывания

**Как реализовано Blue-Green-развертывание с Istio?**

Используются два слота: активный обслуживает запросы, в неактивный устанавливается кандидат. После проверки готовности и ответов Istio переключает на него весь трафик; предыдущий слот сохраняется для отката. Переключения проверены в локальном kind-кластере. [Инструкция Istio](infrastructure/kubernetes/istio/README.txt).

**Как настроены Canary-релизы?**

Доля трафика кандидата увеличивается по ступеням **10 → 25 → 50 → 100%** для API и frontend. На каждой ступени проверяются ответы обеих используемых версий, отсутствие ошибок и p95 ≤ 1 с; собирается минимум 60 выборок проверок. Пороги заданы в [release-policy.yaml](infrastructure/kubernetes/istio/release-policy.yaml).

**Как выполняется автоматический rollback при проблемах?**

При нарушении критериев контроллер возвращает трафик на baseline, проверяет его доступность и завершает доставку с ошибкой. Для восстановления после аварийного прерывания предусмотрен отдельный [rollback workflow](.github/workflows/rollback.yml); при потере связи с кластером он запускается после её восстановления. Успешные и аварийные сценарии сохранены в [локальном протоколе](infrastructure/kubernetes/istio/verification.txt).

## Этап 5. Мониторинг и observability

### 5.1. Метрики и дашборды

**Как Prometheus собирает метрики приложения и инфраструктуры?**

API экспортирует `/metrics`: частоту и статусы HTTP-запросов, задержки, число предсказаний и ошибки инференса. Prometheus также собирает ресурсы хоста через node exporter и контейнеров через cAdvisor. Источники заданы в [prometheus.yml](monitoring/prometheus/prometheus.yml), локальный стек запускается командой `make monitoring`.

**Какие комплексные дашборды созданы в Grafana?**

[Дашборд системы](monitoring/grafana/dashboards/scoring-system.json) показывает доступность API, RPS, HTTP 5xx, p95 инференса, CPU, RAM, диск и алерты. Дополнительно подготовлены панели логов, дрифта и автоматизации переобучения. Datasources и дашборды загружаются автоматически; панели Kubernetes требуют подключения соответствующих источников метрик.

### 5.2. Логирование

**Как настроено централизованное логирование?**

Выбран **Loki stack**: Grafana Alloy собирает Docker logs и передаёт их в Loki с метками сервиса и Compose-проекта. API пишет структурированные события успешного предсказания и ошибки инференса без исходных клиентских признаков. Конфигурация сборщика — [config.alloy](monitoring/alloy/config.alloy).

**Создан ли дашборд для анализа логов?**

Да, [«Scoring: анализ логов»](monitoring/grafana/dashboards/scoring-logs.json) содержит журнал API и количество ошибок за минуту. Дашборд использует Loki и позволяет сопоставлять события с периодом инцидента.

### 5.3. Алертинг

**Какие алерты настроены по метрикам и логам?**

[Prometheus rules](monitoring/prometheus/alerts.yml) контролируют недоступность API, долю ошибок выше 5%, p95 инференса выше 500 мс, нехватку RAM/диска и отказ компонентов мониторинга. [Loki rule](monitoring/loki/rules/fake/alerts.yml) обнаруживает более пяти ошибок инференса за минуту. Доставка и разрешение алертов проверены в локальном Alertmanager; внешние уведомления не настроены.

**Как подготовлено реагирование на инциденты?**

Создан [runbook](monitoring/RUNBOOK.md) с диагностикой, действиями восстановления и проверкой результата для каждого типа алерта. В [локальных сценариях](monitoring/verification.txt) проверены отказ API, ошибки загрузки модели, появление алертов и их разрешение после восстановления.

## Этап 6. Мониторинг дрифта и управление моделями

### 6.1. Детектирование дрифта

**Как Evidently AI используется для мониторинга data drift?**

[Модуль мониторинга](src/monitoring/model_drift.py) сравнивает эталонное и текущее окна через Evidently: PSI рассчитывается для 23 исходных признаков и вероятности дефолта. Data drift фиксируется, если PSI выше 0,2 как минимум у 20% исходных признаков; минимальное окно — 200 записей. Сценарии baseline и искусственного сдвига воспроизводятся через `make stage6-drift`.

**Как отслеживаются concept drift и model performance decay?**

По зрелым фактическим меткам рассчитываются ROC-AUC, log loss и остатки `target − probability`. Падение AUC более чем на 0,03 или рост log loss более чем на 0,05 считается ухудшением качества; изменение остатков при отсутствии feature drift даёт сигнал подозрения на concept drift. Это диагностический сигнал: без достаточных зрелых меток состояние качества остаётся неизвестным. [Пороги и контракт меток](monitoring/stage6/README.md).

**Какие дашборды созданы для визуализации дрифта?**

Подготовлены HTML-отчёты Evidently и [Grafana dashboard](monitoring/grafana/dashboards/scoring-drift.json) для PSI, качества и состояний дрифта. Команда `make stage6-monitoring` подключает метрики к работающему стеку. Демонстрационные данные и алерты помечены как симуляция.

### 6.2. Managed-сервисы для моделей

**Как развернут Seldon Core для управления моделями?**

Локально развернут **Seldon Core 2** с scheduler, agent, Envoy и MLServer; зарегистрированы ONNX FP32 и INT8. Эксперимент проверяет переход моделей в состояние `ModelAvailable` и реальные запросы инференса. Запуск: `make stage6-up`; облачная HA-установка этим экспериментом не подтверждается. [Протокол](monitoring/stage6/verification.txt).

**Как реализовано A/B-тестирование разных версий?**

Gateway перед Seldon распределяет запросы между FP32 и INT8 в пропорции 50/50 по хешу `X-Request-ID`; повторный запрос с тем же ID сохраняет вариант. Локально проверены маршрутизация и ответы обеих моделей. Сравнение на исторической выборке не подтверждает причинный эффект реального online A/B-эксперимента.

**Как настроен shadow deployment?**

Клиент получает ответ основной FP32-модели, а копия запроса асинхронно отправляется в INT8. Ошибки и переполнение ограниченной очереди shadow учитываются отдельно и не меняют основной ответ. Разницы предсказаний сохраняются для анализа; автоматическое продвижение shadow-модели не включено. [Описание механизма](monitoring/stage6/README.md).

## Этап 7. Пайплайн переобучения и автоматизация

### 7.1. Автоматическое переобучение

**Какой Airflow DAG выполняет регулярное переобучение?**

[DAG `credit_retraining`](airflow/dags/credit_retraining.py) запускается каждый понедельник в **05:00 по Москве** и выполняет prepare → train → validate → publish. Разрешён один активный запуск; успешные этапы сохраняют состояние для повторной попытки. Кандидат создаётся отдельно от действующей модели.

**Как настроены триггеры по новым данным и дрифту?**

DAG `credit_retraining_events` каждые пять минут проверяет inbox новых CSV и summary мониторинга дрифта. События data drift, performance decay и подозрения на concept drift могут запускать обучение; хеш события и временная блокировка предотвращают дубли. Симуляционные события допускаются только в явно включённом демонстрационном режиме. [Контракт событий](monitoring/stage7/README.md).

**Как автоматически тестируются новые модели?**

Кандидат проверяется на фиксированном holdout: ROC-AUC ≥ 0,65 с падением относительно champion не более 0,01, рост log loss ≤ 0,03, расхождение исходной модели и ONNX ≤ 1e-5 и p95 CPU-инференса ≤ 100 мс. Провал блокирует публикацию; успешный кандидат регистрируется в Seldon и получает комплект артефактов с хешами. Локальный Airflow не заменяет production автоматически. [Протокол проверки](monitoring/stage7/verification.txt).

### 7.2. Горизонтальное масштабирование (опционально)

**Как настроено автоматическое масштабирование кластера?**

Подготовлены [HPA](infrastructure/stage7/autoscaling.yaml) по CPU 60% с диапазоном **2–6 реплик** и [автомасштабирование node groups](infrastructure/modules/kubernetes/node_group.tf) через min/initial/max. Локально под нагрузкой проверено увеличение числа Docker-реплик с двух до четырёх по CPU. Автоматическое добавление облачных узлов не проверялось; для HPA нужны metrics-server и requests ресурсов.

**Как реализована географическая репликация сервисов?**

Подготовлен [сценарий двух регионов](scripts/stage7_geo.py): отдельные Kubernetes contexts, одинаковый релиз в двух кластерах и HAProxy-конфигурация переключения между региональными endpoints. Локально проверены отказ реплики и failover site-a → site-b на одном хосте. Реальное размещение в разных регионах, внешний edge и DNS-переключение не подтверждены.

**Как устроено кеширование с Redis?**

[Кеш предсказаний](src/api/prediction_cache.py) использует HMAC-хеш запроса и хеши модели/скейлера, поэтому новая версия артефактов получает отдельное пространство ключей. TTL по умолчанию — **60 секунд**; при недоступности или повреждении кеша API выполняет обычный инференс. События hit/miss/error экспортируются в метрики, отказ Redis проверен локально. Параметры и результаты приведены в [документации этапа 7](monitoring/stage7/README.md).

## Измеренные результаты

По сохранённым [результатам квантизации](reports/quantization.json) на 6000 объектах:

| Показатель | ONNX FP32 | ONNX INT8 |
| --- | --- | --- |
| Размер файла | 61 453 байт | 22 202 байт (**−63,9%**) |
| ROC-AUC | 0,773949 | 0,772931 |
| F1 | 0,521030 | 0,513539 |

Падение метрик после квантизации укладывается в порог 0,01. В локальном CPU benchmark при одном CPU и одном клиенте p50 составил **0,208 мс для PyTorch** и **0,112 мс для ONNX FP32**. Замеры включают предобработку и инференс, без HTTP и сети; результат не является проверкой производительности облачных инстансов. Чистый GPU-инференс INT8 не подтверждён из-за CPU fallback.

## Быстрый запуск

Требуются Python **3.13**, `uv`, `make`; для контейнеров — Docker Compose. Из корня проекта:

```bash
make requirements
make data               # нужен доступ к Kaggle
make prepare-data       # проверка и подготовка данных для обучения
make train-nn           # обучение, ONNX, валидация и квантизация
make api                # Swagger: http://localhost:8000/docs
```

После подготовки модели `docker compose up --build -d` запускает API и frontend на [localhost:8501](http://localhost:8501). Проверки: `uv run pytest tests`; сравнение моделей: `make benchmark-nn`. Подробные команды — в [учебном гайде](docs/README.md).

## Команды Make

Команды выполняются из корня проекта. Зависимости устанавливаются через `uv`;
контейнерные стенды требуют Linux, Docker и Docker Compose. Для обучения нужны
подготовленные данные, для ONNX API и демо — модель и скейлер в `models/`.
Для этапов 6–7 дополнительно нужны INT8-модель и processed CSV.

### Окружение и проверки

| Команда | Что делает |
| --- | --- |
| `make help` или `make` | Показывает доступные команды и краткие описания. |
| `make create_environment` | Создаёт виртуальное окружение Python 3.13 через `uv venv`. |
| `make requirements` | Устанавливает зависимости через `uv sync`. |
| `make test` | Запускает тесты из `tests/` текущим интерпретатором `python`. |
| `make lint` | Проверяет `src/` и `tests/` с помощью Flake8, isort и Black. |
| `make format` | Форматирует `src/` и `tests/` с помощью isort и Black. |
| `make clean` | Удаляет Python bytecode и каталоги `__pycache__`. |

Для `make test` активируйте окружение: `source .venv/bin/activate`.
Если команда `python` недоступна, справку можно открыть через
`make help PYTHON_INTERPRETER=python3`.

### Данные, модели и API

| Команда | Что делает |
| --- | --- |
| `make data` | Скачивает датасет в `data/raw/`. |
| `make prepare-data` | Проверяет и очищает данные, сохраняет результат в `data/processed/`. |
| `make train` | Обучает и регистрирует лучшую классическую модель скоринга. |
| `make train-nn` | Обучает нейросеть, экспортирует и проверяет ONNX, создаёт и проверяет INT8-версию. |
| `make benchmark-nn` | Сравнивает PyTorch FP32, ONNX FP32 и INT8 на CPU и доступном GPU. |
| `make benchmark-nn-gpu` | Устанавливает ONNX Runtime GPU в отдельный каталог и запускает benchmark CPU/CUDA. |
| `make api` | Запускает ONNX API: [Swagger](http://localhost:8000/docs). |
| `make test-api` | Отправляет примеры запросов в уже запущенный API. Алиасы: `make test_my_api`, `make test_api.py`. |
| `make psi_test` | Сравнивает PSI признака и вероятностей через работающий API на обычной и искусственно сдвинутой выборках. |
| `make mlflow` | Запускает [MLflow](http://localhost:5000), сохраняет базу и артефакты в `artifacts/mlflow/`. |

Параметры передаются после имени команды:

```bash
make api APP_PORT=8001
make test-api APP_PORT=8001
make api MODEL_BACKEND=joblib
make benchmark-nn BENCHMARK_ARGS="--cpu-cores 1 --batch-sizes 1 --concurrency 1"
make mlflow MLFLOW_PORT=5001
```

API и MLflow работают в текущем терминале; остановка — `Ctrl+C`.

### Этап 5: мониторинг приложения

| Команда | Что делает |
| --- | --- |
| `make monitoring` | Собирает и запускает API, frontend и стек мониторинга; требует `GRAFANA_ADMIN_PASSWORD`. |
| `make monitoring-down` | Останавливает основной стек, сохраняя данные в volumes; нужен тот же параметр пароля. |
| `make monitoring-demo` | Запускает отдельное ONNX-демо с постоянной нагрузкой, ошибками 503 и проверкой данных во всех 14 панелях Grafana. |
| `make monitoring-demo-logs` | Показывает счётчики запросов и ошибок генератора; выход из просмотра — `Ctrl+C`. |
| `make monitoring-demo-down` | Останавливает demo-стек, сохраняя историю метрик и логов. |
| `make monitoring-experiment` | Проверяет ошибки inference, отказ API, доставку и снятие алертов; занимает около 10–12 минут, сохраняет стенд. |
| `make monitoring-experiment-down` | Останавливает стенд эксперимента с сохранением истории. |

```bash
GRAFANA_ADMIN_PASSWORD='local-monitoring-password' make monitoring
GRAFANA_ADMIN_PASSWORD='local-monitoring-password' make monitoring-down
# Либо отдельное демо:
make monitoring-demo DEMO_REQUESTS=600 DEMO_RPS=5 DEMO_OPEN_BROWSER=0
```

У demo `DEMO_REQUESTS=0` означает непрерывную нагрузку; `DEMO_RPS` задаёт
верхнюю интенсивность запросов, `DEMO_OPEN_BROWSER=0` отключает открытие браузера.
[Grafana этапа 5](http://localhost:3000/d/scoring-local): `admin` / `isolated-smoke-test`.
Графики demo обновляются каждые 5 секунд. Основной стек, demo этапа 5 и demo
этапа 6 используют одинаковые порты мониторинга — запускайте их по очереди.
`monitoring-demo` и `monitoring-experiment` также используют один Compose project.
Подробности: [мониторинг](monitoring/README.md).

### Этап 6: дрифт, Seldon, A/B и shadow

| Команда | Что делает |
| --- | --- |
| `make stage6-up` | Собирает и запускает Seldon Core 2, регистрирует FP32/INT8 и ждёт готовности обеих моделей. |
| `make stage6-drift` | Рассчитывает baseline, data drift и concept drift через ONNX и Evidently; сохраняет отчёты в `artifacts/stage6/drift/`. |
| `make stage6-experiment` | Запускает Seldon, рассчитывает дрифт, проверяет 200 A/B и 200 shadow запросов; сохраняет `artifacts/stage6/comparison.json`. |
| `make stage6-monitoring` | Подключает существующий Prometheus основного стенда или `scoring-observability-test` к сети Seldon; сам мониторинг не запускает. |
| `make stage6-test` | Проверяет расчёт дрифта, зрелость меток, A/B-маршрутизацию и изоляцию shadow в `tests/test_stage6.py`. |
| `make stage6-down` | Останавливает базовые сервисы этапа 6 с сохранением моделей и результатов. |
| `make stage6-demo` | Запускает полный demo-стек с Grafana, постоянным A/B/shadow трафиком и пересчётом окон дрифта. |
| `make stage6-demo-logs` | Показывает фазы дрифта и результаты генератора запросов. |
| `make stage6-demo-down` | Останавливает весь demo-стек этапа 6, включая Seldon и мониторинг, сохраняя историю. |

```bash
make stage6-demo
# Или задать интервал окон (минимум 20 секунд):
STAGE6_WINDOW_SECONDS=30 DEMO_OPEN_BROWSER=0 make stage6-demo
```

[Grafana этапа 6](http://localhost:3000/d/scoring-drift): `admin` / `stage6-demo-local`.
[Отчёты Evidently](http://localhost:18081/), [Swagger gateway](http://localhost:18080/docs).
Окна по умолчанию меняются каждые 45 секунд:
baseline → data drift → concept drift → baseline. Обновление графиков — 5 секунд.
После завершения стартовой проверки demo продолжает работать в Docker.
Данные и метки для сдвигов симулируются; модель выполняет настоящий ONNX inference.
Подробности: [этап 6](monitoring/stage6/README.md).

### Этап 7: переобучение и масштабирование

| Команда | Что делает |
| --- | --- |
| `make stage7-up` | Запускает зависимости Seldon этапа 6, Airflow, training worker, Redis, ONNX-реплики и балансировщик. |
| `make stage7-retrain` | Выполняет Airflow DAG переобучения, проверяет ONNX и допускает кандидата к регистрации в Seldon при прохождении quality gate. |
| `make stage7-events` | Создаёт demo batch и проверяет запуск переобучения через DAG событий новых данных. |
| `make stage7-candidate` | Проверяет последнего кандидата и собирает его Docker-образ; действующая модель сохраняется. |
| `make stage7-load` | Проверяет отказ Redis, переключение реплик/площадок и увеличение числа реплик под CPU-нагрузкой. |
| `make stage7-experiment` | Запускает стенд и последовательно выполняет переобучение, проверку событий, сборку кандидата и нагрузочные сценарии. |
| `make stage7-credentials` | Показывает сгенерированные учётные данные локального Airflow. |
| `make stage7-monitoring` | Подключает работающий мониторинг к метрикам переобучения, Redis и реплик. |
| `make stage7-test` | Проверяет quality gate, защиту holdout, кеширование и правила автомасштабирования. |
| `make stage7-down` | Останавливает этап 7, сохраняя историю Airflow и артефакты; Seldon этапа 6 останавливается отдельно. |

Для отдельных сценариев сначала выполните `make stage7-up`, затем
`make stage7-retrain`, `make stage7-events` или `make stage7-load`.
Для `make stage7-candidate` нужен результат завершённого переобучения.
[Airflow](http://localhost:28080), [API с балансировкой](http://localhost:28000/docs).
Подробности: [этап 7](monitoring/stage7/README.md).

