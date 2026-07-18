<div dir="rtl" lang="fa">

# providerهای دیتابیس

EnterPipeLite اتصال دیتابیس را با resource providerهای نام‌گذاری‌شده انجام می‌دهد. decoratorهای endpoint فقط به نام provider و mapping پارامترها اشاره می‌کنند؛ DSN و credential واقعی باید در `.env` یا environment variable باشد.

## نصب extraها

<div dir="ltr">

```bash
python -m pip install -e .[postgres]
python -m pip install -e .[mysql]
python -m pip install -e .[mssql]
```

</div>

## تعریف provider در block واحد resources

همه integrationها با یک ساختار واحد در سطح app معرفی می‌شوند. کلید، نام resource است؛ `type` نوع provider را مشخص می‌کند و سایر فیلدها مخصوص همان provider هستند:

<div dir="ltr">

```python
from enterpipelite import EnterPipeApp

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {"type": "postgres", "dsn_env": "ENTERPIPE_POSTGRES_DSN"}
        }
    }
).build()
```

</div>

## operation پارامتری

در SQL از placeholder مشترک `:name` استفاده کنید. EnterPipeLite آن را به placeholder مخصوص driver تبدیل می‌کند و مقدارها را جداگانه به driver می‌دهد.

<div dir="ltr">

```python
from enterpipelite import get

@get(
    "/products/{product_id}",
    operations=[{
        "resource": "main_db",
        "action": "select",
        "result_name": "product",
        "params": {
            "statement": "SELECT id, name FROM products WHERE id = :product_id",
            "parameters": {"product_id": "product_id"},
            "fetch": "one",
        },
    }],
)
async def get_product(product: dict):
    return product
```

</div>

اگر handler نام نتیجه operation را به‌عنوان پارامتر نپذیرد، EnterPipeLite خروجی operation را مستقیماً داخل response envelope استاندارد برمی‌گرداند.

## query file و catalogهای TOML برای statementها

برای یک query در هر فایل، از فایل UTF-8 با پسوند `.sql` استفاده کنید و فقط `statement_file` را بدهید؛ فایل `.sql` مقدار `statement_name` نمی‌پذیرد. برای catalog مشترک از فایل `.toml` استفاده کنید و entry را با هر دو فیلد `statement_file` و `statement_name` انتخاب کنید.

برای query fileهای قابل‌استفاده مجدد، یک `statement_root` ثابت روی resource دیتابیس تنظیم کنید. root را از `__file__` بسازید، نه از working directory پردازش:

<div dir="ltr">

```python
from pathlib import Path

STATEMENT_ROOT = Path(__file__).resolve().parent / "queries"

app = EnterPipeApp(
    resources_config={
        "resources": {
            "main_db": {
                "type": "postgres",
                "dsn_env": "ENTERPIPE_POSTGRES_DSN",
                "statement_root": str(STATEMENT_ROOT),
            }
        }
    }
).build()
```

</div>

catalog یک فایل TOML با یک table به نام `[statements]` است:

<div dir="ltr">

```toml
[statements]
get_product = "SELECT id, name FROM products WHERE id = :product_id"
```

</div>

در decorator به آن ارجاع دهید:

<div dir="ltr">

```python
"params": {
    "statement_file": "products.toml",
    "statement_name": "get_product",
    "parameters": {"product_id": "product_id"},
    "fetch": "one",
}
```

</div>

فایل catalog باید UTF-8 باشد، مقدار statementها باید string غیرخالی باشد و key تکراری TOML معتبر نیست. `statement_file` باید مسیر relative و داخل `statement_root` باشد؛ مسیر absolute و traversal به بیرون root رد می‌شود. root هنگام ساخت provider به مسیر canonical تبدیل می‌شود و reload از یک file handle بازشده انجام می‌گیرد تا تعویض pathname در میانه خواندن پذیرفته نشود. `statement_file` و `statement_name` هر دو config هستند و هرگز نباید از request گرفته شوند. `statement` inline را هم‌زمان با فیلدهای catalog ندهید.

catalogها بر اساس مسیر resolve‌شده و metadata فایل، شامل identity، اندازه، زمان modification و change، cache می‌شوند تا فایل بدون تغییر در هر request دوباره خوانده نشود. فایل تغییرکرده در operation بعدی reload می‌شود؛ فایل مفقود یا نامعتبر باعث failure همان operation می‌شود و framework نباید statement قدیمی را بی‌صدا استفاده کند. این reload برای deployment کنترل‌شده و development است، نه برای writable کردن query file توسط API client. catalogهای query را به‌عنوان application data package و به‌صورت trusted و read-only deploy کنید. اگر یک writer دارای دسترسی ویژه همه metadata را عمداً حفظ کند، پس از deployment باید `provider.invalidate_statement_cache()` یا `invalidate_statement_cache("relative/path.sql")` را صریحاً فراخوانی کنید.

## حالت‌های fetch

- `many`: لیست rowها
- `one`: یک row یا `null`
- `value`: یک مقدار scalar
- `none`: وضعیت command یا metadata مربوط به affected rows

## تست integration

تست‌های دیتابیس واقعی اختیاری هستند و فقط در صورت تنظیم envهای زیر اجرا می‌شوند:

- `ENTERPIPE_TEST_POSTGRES_DSN`
- `ENTERPIPE_TEST_MYSQL_DSN`
- `ENTERPIPE_TEST_MSSQL_DSN`

</div>
