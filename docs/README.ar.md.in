# AttestWright

<p align="center"><img src="docs/banner.svg" alt="AttestWright banner"></p>

**هل تطابق ملاحظات الإصدار ما اختُبر فعلًا؟**

الإصدار العام الأول v0.1.0 مرخّص بموجب Apache-2.0. تقارن الأداة ادعاءً محددًا في ملاحظات الإصدار بملخص JUnit موقّع وملف يختاره المراجع.

## تثبيت سريع

```bash
npx skills add QidarSarhan/attestwright
```

## تجربة سريعة

شغّل الأوامر التالية من جذر المستودع في صدفة POSIX باستخدام Python 3.11 أو أحدث. تأكّد من أن مسار OpenSSL الموثوق مطلق وخارج مجلد البيانات. في Windows استخدم `py -3 -I` وضع المسار المطلق للملف التنفيذي بدلًا من `"$OPENSSL_PATH"`.

```sh
OPENSSL_PATH="$(command -v openssl)"
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "$OPENSSL_PATH"
python3 -I skills/attestwright/scripts/attestwright.py demo --openssl "$OPENSSL_PATH" --stage tampered
```

النتيجة المتوقعة للمثال الأصلي هي `VERIFIED` برمز خروج 0. بعد تعديل النص تصبح النتيجة `TAMPERED` والسبب `CLAIM_DIGEST_MISMATCH` برمز خروج 1. أضف `--format json` للحصول على نتيجة منظّمة. راجع [المخرجات المتوقعة](docs/demo/attestwright-output.txt).

يتحقق الأمر `verify` من التوقيع بالمفتاح العام المحدد، ونص الادعاء ومعرّفه، وبصمة الملف المختار، وسياسة الملخص. يبقى تقييم هوية الموقّع ومصدر التقرير ومدى كفاية الأدلة مسؤولية المراجع. يفحص الأمر `embed` بنية DSSE ومخطط البيان وارتباطه بمعرّف الادعاء وبصمته، ولا يتحقق من التوقيع.

يتطلب التحقق دعم Ed25519 مع `pkeyutl -verify -rawin` واجتياز الاختبارين الإيجابي والسلبي الموضّحين في [تعليمات المهارة](skills/attestwright/SKILL.md). راجع [تنسيق المدخلات](skills/attestwright/references/input-format.md) و[حدود الاستخدام](skills/attestwright/references/limits.md).

## بناء الحزمة وتثبيتها

لفحص المصادر والبيانات الوصفية ثم إنشاء الحزمة، شغّل الأمرين التاليين من جذر المستودع.

```sh
python3 -I tools/build.py --check
python3 -I tools/build.py --dist
```

يفحص البرنامج صياغة شيفرة Python ويقارن بصمات SHA-256 لملفات المثال السبعة بالقيم المثبّتة. شغّل مرحلتي التجربة لاختبار التحقق الفعلي باستخدام OpenSSL. خصّص مجلد `dist/` لملفّي `dist/attestwright-skill.zip` و`dist/SHA256SUMS` فقط.

انسخ مجلد `attestwright/` كاملًا من الأرشيف إلى مجلد المهارات لدى المضيف، أو انسخ `skills/attestwright/` من المستودع. راجع [مسارات التثبيت واختبارات التكامل المستمر](README.md#install). اطلب تشغيل المهارة صراحةً واختبرها بالمثال قبل استخدام بياناتك.
