<div dir="rtl" lang="fa">

# سیاست انتشار و سازگاری

نسخه `1.0.0a2` از EnterPipeLite یک prerelease در مرحله Alpha است. Python 3.11 تا 3.14 زمانی
پشتیبانی می‌شوند که matrix مربوط به release CI روی همه آن‌ها موفق باشد.

## API عمومی

API مستندشده top-level، namespaceهای `enterpipelite.resources` و `enterpipelite.security`، base
classهای provider، recordهای operation/context مورد استفاده templateهای plugin، نام entry-point
groupها، فیلدهای response envelope و error codeهای مستندشده عمومی محسوب می‌شوند. سایر جزئیات
پیاده‌سازی ممکن است تا نسخه پایدار 1.0 تغییر کنند.

## Versioning و deprecation

پس از نسخه پایدار `1.0.0` پروژه از Semantic Versioning پیروی می‌کند. در دوره Alpha ممکن است در
prereleaseها تغییر breaking رخ دهد و همه تغییرها در `CHANGELOG.md` ثبت می‌شوند. در دوره Alpha ممکن
است compatibility path منسوخ‌شده میان prereleaseها حذف شود، به شرط آنکه changelog و راهنمای migration
این تغییر را مشخص کنند. پس از stable، API منسوخ‌شده معمولاً حداقل یک minor release باقی می‌ماند و پیش
از حذف `DeprecationWarning` می‌دهد.

## نصب و extraها

برای prerelease از `pip install --pre enterpipelite` استفاده کنید. extraها dependencyهای سنگین را
از نصب پایه جدا می‌کنند. aliasهای `jwt`، `auth` و `security` در دوره compatibility نسخه 1.x عمداً
همان dependency اعتبارسنجی JWT را نصب می‌کنند.

## راهنمای production

برای cache یا limit مشترک میان workerها از implementation مبتنی بر Redis استفاده کنید. timeout
محدود و TLS را برای HTTP، Redis و Kafka در صورت امکان فعال کنید و از service account با حداقل
دسترسی استفاده کنید. DSN مربوط به integration test نباید به سیستم مشترک یا production اشاره کند.

## gateهای انتشار

release candidate باید lint، format، type check سخت‌گیرانه، تست همه Pythonهای اعلام‌شده، build
templateها، اعتبارسنجی wheel/sdist، نصب clean artifact، dependency audit و بررسی network-free بودن
example/OpenAPI را پاس کند. Git tag باید با metadata پکیج و changelog برابر باشد.

</div>
