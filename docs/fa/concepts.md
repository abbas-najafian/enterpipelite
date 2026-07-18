<div dir="rtl" lang="fa">

# مفاهیم

EnterPipeLite بر پایه decorator طراحی شده است. کد پایتون metadata endpoint، validation، authorization و reference به integrationها را اعلام می‌کند. مقادیر حساس و اطلاعات واقعی اتصال از `.env` خوانده می‌شوند.

هسته فعلی برای HTTP routing و OpenAPI از FastAPI استفاده می‌کند. integrationها به‌صورت resource provider تعریف می‌شوند تا دیتابیس، HTTP، cache، Sentry، Redis، Kafka و adapterهای آینده مستقل از API اصلی endpoint توسعه پیدا کنند.

ثبت resourceها در سطح app و با یک ساختار واحد انجام می‌شود: یک block به نام `resources` را به `EnterPipeApp(resources_config=...)` بدهید یا همان JSON را از طریق `ENTERPIPE_RESOURCES` / `ENTERPIPE_RESOURCES_FILE` فراهم کنید. دیتابیس، HTTP API، cache/Redis، Kafka، log، Sentry و integrationهای آینده همگی همین شکل را دارند: کلید، نام resource است؛ `type` نوع provider را مشخص می‌کند و سایر فیلدها مخصوص همان provider هستند. providerها به‌صورت پیش‌فرض lazy و هنگام اولین استفاده connect می‌شوند و در shutdown به‌صورت خودکار close می‌شوند؛ بنابراین برنامه‌نویس endpoint در حالت معمول نیازی به فراخوانی open/connect/close/disconnect ندارد.

دسته‌بندی endpointها یک لایه معنایی روی OpenAPI tag است. با `category` یا `categories` در decorator، Swagger UI عملیات را بر اساس همین دسته‌ها گروه‌بندی می‌کند.

## حالت‌های endpoint

EnterPipeLite حالت endpoint را محاسبه می‌کند و در OpenAPI با `x-enterpipe-mode` نمایش می‌دهد:

- `handler`: هیچ `operations`ای تعریف نشده است. برنامه‌نویس تمام منطق business را در بدنه تابع Python می‌نویسد.
- `operation`: operationهای declarative وجود دارند و خروجی آن‌ها مستقیماً در envelope برگردانده می‌شود.
- `hybrid`: operationهای declarative ابتدا اجرا می‌شوند و نتیجه آن‌ها برای تکمیل orchestration یا transformation به handler تزریق می‌شود.

در هر سه حالت lifecycle EnterPipeLite حفظ می‌شود: validation، OpenAPI، authorization، caching، exception normalization، execution-time metadata و response envelope استاندارد. حالت handler باعث bypass شدن envelope نمی‌شود؛ اگر handler باید status code متفاوت بدهد از `EndpointResult` استفاده کنید.

## امنیت endpoint

`auth` در decorator، endpoint را عمومی یا محافظت‌شده می‌کند. application می‌تواند چند provider با type متفاوت یا یکسان و نام‌های مستقل تعریف کند، اما هر endpoint عمومی است یا دقیقاً یک `provider` نام‌دار را همراه `scopes`، `roles` و `optional` انتخاب می‌کند؛ endpointهای مختلف می‌توانند providerهای متفاوتی داشته باشند. provider انتخاب‌شده یک `Principal` می‌سازد و EnterPipeLite scope/roleهای لازم را بررسی می‌کند؛ handler می‌تواند `principal: Principal` یا پارامتر `principal` را بپذیرد.

API key جدید بر پایه `Consumer` و `Credential` است: کلید خام در store نگهداری نمی‌شود و provider فقط digest HMAC نسخه‌دار را lookup می‌کند. credentialهای `active` و `retiring` معتبرند؛ `revoked` یا credential خارج از بازه اعتبار رد می‌شود. JWT و OIDC نیز bearer token از پیش صادرشده را برای resource server validate می‌کنند، نه login مرورگر یا token flow را.

`rate_limit` یک policy fixed-window به endpoint می‌افزاید. partition می‌تواند `consumer`، `principal`، `ip` یا `global` باشد. limiter پس از authentication و پیش از cache اجرا می‌شود، پس cache hit هم سهمیه مصرف می‌کند. پاسخ‌های مجاز headerهای `RateLimit-*` دارند؛ عبور از سقف `429` با `Retry-After` و backend limiter غیرقابل‌دسترس `503` است. OpenAPI schemeهای auth، scopeهای لازم و `x-enterpipe-rate-limit` را ثبت می‌کند.

برای config و مدل کامل به [امنیت](security.md)، برای API key و rotation به [API key و consumerها](api-keys.md)، برای bearer JWT/OIDC به [JWT، JWKS و OIDC](jwt-oidc.md) و برای limiterها به [محدودسازی نرخ](rate-limiting.md) رجوع کنید.

کش پاسخ endpoint نیز از همین مدل resource provider استفاده می‌کند. cache provider با یک نام ثبت می‌شود و endpoint با metadata مثل `cache={...}` به‌صورت اختیاری آن را فعال می‌کند. در cache hit یک response envelope تازه با execution time جدید برگردانده می‌شود و operationهای declarative و handler اجرا نمی‌شوند. cache providerهای داخلی شامل `memory_cache` درون‌پردازه‌ای و `redis_cache` مبتنی بر Redis هستند؛ URL اتصال Redis فقط از طریق نام env var مثل `url_env` ارجاع داده می‌شود.

Redis و Kafka همچنین می‌توانند به‌عنوان data source عمومی در `operations` endpoint استفاده شوند. برای خواندن/نوشتن Redis از `redis_data` و برای publish event یا bounded polling از Kafka از `kafka` استفاده کنید. هر operation می‌تواند callbackهای `before` و `after` داشته باشد تا قبل از فراخوانی data source پارامترهای map‌شده را تغییر دهد و بعد از فراخوانی، نتیجه provider را normalize کند.

نام محصول EnterPipeLite است، اما package استاندارد برای import در Python به‌صورت lowercase یعنی `enterpipelite` حفظ می‌شود. کد core زیر `enterpipelite.core` و ماژول‌های data source زیر `enterpipelite.resources` قرار دارند.

</div>
