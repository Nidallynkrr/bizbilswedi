# بيزنس بالسويدي — نشر تلقائي على فيسبوك وإنستغرام

صفحة عربية تشرح قوانين تأسيس الشركات والضرائب والمحاسبة والبنوك في السويد.
النظام ينشر **منشوراً مع صورة يومياً الساعة 12:00 ظهراً و 20:00 مساءً (بتوقيت ستوكهولم)** على صفحة فيسبوك وحساب إنستغرام المرتبط بها — تلقائياً عبر GitHub Actions، بدون أي خادم.

## محتويات المستودع

| الملف | الوظيفة |
|---|---|
| `content/posts.json` | بنك المحتوى: 60 منشوراً جاهزاً (30 يوماً × 2) بالترتيب الذي سيُنشر |
| `render.py` | يرسم صورة كل منشور (1080×1350) بالعربي من اليمين لليسار |
| `post.py` | يختار المنشور التالي، يرسم الصورة، وينشرها على فيسبوك ثم إنستغرام |
| `config.json` | الاسم، الهاشتاغات، التنويه، أوقات النشر |
| `.github/workflows/post.yml` | الجدولة التلقائية |
| `state/posted.json` | سجل ما نُشر (يُحدَّث تلقائياً — لا تعدّله يدوياً) |
| `branding/` | صورة الملف الشخصي وصورة الغلاف |
| `previews/` | معاينة لكل الصور الستين |

---

## خطوات التشغيل (مرة واحدة، حوالي 30–45 دقيقة)

### 1) أنشئ صفحة فيسبوك
1. فيسبوك ← **Pages** ← **Create new Page**.
2. الاسم: **بيزنس بالسويدي** · الفئة: **Education** (أو *Business consultant*… لكن Education أدق لأنها صفحة معلومات).
3. ارفع `branding/profile_1080.jpg` كصورة شخصية و `branding/cover_1640x624.jpg` كغلاف.
4. النبذة (Bio):
   > قوانين الشركات والضرائب والمحاسبة والبنوك في السويد… بالعربي وببساطة 🇸🇪 منشور جديد يومياً 12:00 و 20:00. معلومات عامة وليست استشارة.

### 2) أنشئ حساب إنستغرام واربطه بالصفحة
1. أنشئ حساباً باسم المستخدم **@bizbilswedi** (إذا كان محجوزاً: `@bizbilswedi.se` أو `@business.bilswedi` — وعدّل `handle` في `config.json`).
2. الإعدادات ← **Account type and tools** ← **Switch to professional account** ← اختر **Business**.
3. اربط الحساب بصفحة فيسبوك (من إعدادات الصفحة ← **Linked accounts** ← Instagram، أو من **Accounts Center**).

### 3) أنشئ تطبيق Meta واحصل على المفاتيح
1. ادخل [developers.facebook.com](https://developers.facebook.com) ← **My Apps** ← **Create App**.
2. اختر حالة الاستخدام لإدارة الصفحة (*Manage everything on your Page*) وأضف أيضاً منتج **Instagram** (*API setup with Facebook login*).
3. افتح **Graph API Explorer**، اختر تطبيقك، ثم **Get User Access Token** مع الصلاحيات:
   `pages_show_list, pages_read_engagement, pages_manage_posts, instagram_basic, instagram_content_publish, business_management`
4. افتح **Access Token Debugger** ← الصق التوكن ← **Extend Access Token** (توكن طويل الأمد).
5. في Graph API Explorer، مع التوكن الطويل، نفّذ:
   `GET /me/accounts`
   ستجد صفحتك مع `id` (هذا **FB_PAGE_ID**) و `access_token` (هذا **META_PAGE_TOKEN** — توكن الصفحة المأخوذ من توكن طويل لا ينتهي عادةً).
6. نفّذ: `GET /{FB_PAGE_ID}?fields=instagram_business_account`
   الرقم الظاهر هو **IG_USER_ID**.

> 💡 بما أنك مدير التطبيق والصفحة، تعمل الصلاحيات في وضع التطوير (Development) بدون مراجعة من Meta.
> ⚠️ لا تشارك التوكن مع أحد ولا تضعه داخل أي ملف في المستودع.

### 4) ارفع المشروع إلى GitHub
1. أنشئ مستودعاً جديداً **خاصاً (Private)** مثلاً `Nidal83/bizbilswedi`.
2. ارفع كل الملفات (بما فيها المجلد المخفي `.github`).
   - الأسهل: `git init && git add . && git commit -m "first" && git push` من جهازك، أو **Add file ← Upload files** (تأكد أن مجلد `.github/workflows` رُفع).
3. **Settings ← Secrets and variables ← Actions ← New repository secret** وأضف:
   - `META_PAGE_TOKEN`
   - `FB_PAGE_ID`
   - `IG_USER_ID`
4. **Settings ← Actions ← General ← Workflow permissions** ← اختر **Read and write permissions** (ليحفظ سجل النشر).

### 5) جرّب
1. **Actions ← Post to Facebook + Instagram ← Run workflow** ← فعّل *Dry run* ← شغّل. يجب أن ترى عنوان المنشور الأول والنص في السجل.
2. شغّل مرة ثانية بدون Dry run واكتب في `slot` القيمة `12:00` ← سيُنشر المنشور الأول فوراً على فيسبوك وإنستغرام.
3. بعدها لا تفعل شيئاً — النشر يتم تلقائياً كل يوم.

---

## أسئلة شائعة

**هل النشر في الدقيقة 12:00 بالضبط؟**
GitHub يبدأ المهام المجدولة أحياناً متأخرة بضع دقائق (وقد تصل لنصف ساعة في أوقات الضغط). النظام يتعامل مع ذلك ولا ينشر مرتين. إذا أردت دقة أكبر، استخدم خدمة مثل cron-job.org لتشغيل الـ workflow عبر GitHub API.

**ماذا يحدث بعد 60 منشوراً؟**
يظهر تحذير في GitHub عندما يبقى 6 منشورات، ويتوقف النشر عند انتهائها. أضف منشورات جديدة إلى `content/posts.json` بنفس الشكل (أو اطلب من Claude تجهيز دفعة جديدة).

**إذا نجح فيسبوك وفشل إنستغرام؟**
يُحفظ ذلك في السجل، والتشغيل التالي في نفس الفترة يعيد المحاولة على إنستغرام فقط.

**المبالغ تتغير كل سنة!**
المنشورات التي فيها مبالغ مرتبطة بسنة 2026 مكتوب فيها «لعام 2026». منشور هدية عيد الميلاد (julgåva) فيه تاريخ انتهاء ولا يُنشر بعد 23 ديسمبر 2026. راجع الأرقام في يناير 2027 من صفحة Skatteverket «Belopp och procent».

**إضافة منشور جديد — الشكل:**
```json
{
  "id": 61,
  "cat": "tax",                       // start | tax | books | bank | compare | staff | tip
  "sv": "Moms",                       // المصطلح السويدي بجانب التصنيف
  "title": "عنوان قصير",
  "big": "25%",                       // رقم أو كلمة بارزة في المربع الأصفر (اختياري)
  "bullets": ["نقطة 1", "نقطة 2", "نقطة 3"],
  "caption": "النص الكامل للمنشور…",
  "source": "Skatteverket",
  "expires": "2027-12-31"             // اختياري
}
```
لمعاينة الصور محلياً: `pip install -r requirements.txt` ثم `python render.py 61`.
