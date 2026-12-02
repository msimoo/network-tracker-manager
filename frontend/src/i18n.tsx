import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type Theme = "dark" | "light";
export type Lang = "en" | "ar";

type PageGuideCopy = {
  summary: string;
  steps: { label: string; detail: string }[];
};

const EN: Record<string, string> = {
  "brand.sub": "operations console",
  "guest.eyebrow": "Restricted access",
  "guest.checking": "Checking session…",
  "guest.prompt": "Sign in to browse the directory and control your local network.",
  "guest.username": "Domain username",
  "guest.password": "Password",
  "guest.ad_signin": "Sign in with Active Directory",
  "guest.signing_in": "Signing in…",
  "guest.org_signin": "Organization sign-in",
  "topbar.signout": "Sign out",
  "topbar.portal": "Staff Portal",
  "topbar.quick_find": "Jump to task: unlock, RDP, Wi-Fi, port…",
  "topbar.light": "Light",
  "topbar.dark": "Dark",
  "topbar.lang_toggle": "العربية",
  "rail.scope": "Session scope",
  "rail.none": "none assigned",
  "group.Operations": "Operations",
  "group.Identity & Policy": "Identity & Policy",
  "group.Fleet & Network": "Fleet & Network",
  "group.Governance": "Governance",
  "nav.overview": "Overview",
  "nav.alerts": "Alerts",
  "nav.ops": "Helpdesk & Ops",
  "nav.hospital": "Switch Ports & QR",
  "nav.advanced": "Advanced Ops",
  "nav.directory": "Directory",
  "nav.review": "Review",
  "nav.security": "Security",
  "nav.endpoints": "Endpoints",
  "nav.infrastructure": "Infrastructure",
  "nav.telemetry": "Telemetry",
  "nav.activity": "Activity",
  "nav.status": "Status",
  "guide.badge": "Guide",
  "guide.hide": "Hide guide",
  "guide.show": "How to use",
  "tab.triage": "Live & Triage",
  "tab.apps": "Apps & Maintenance",
  "tab.security": "Security & Policy",
  "tab.power": "Power & Recovery",
};

const AR: Record<string, string> = {
  "brand.sub": "لوحة التحكم والشبكة",
  "guest.eyebrow": "دخول مقيد للمسؤولين",
  "guest.checking": "جاري التحقق من الجلسة…",
  "guest.prompt": "سجّل الدخول لإدارة الدليل النشط والتحكم بجميع أجهزة ومستخدمي الشبكة المحلية.",
  "guest.username": "اسم مستخدم النطاق",
  "guest.password": "كلمة المرور",
  "guest.ad_signin": "تسجيل الدخول بحساب Active Directory",
  "guest.signing_in": "جاري تسجيل الدخول…",
  "guest.org_signin": "تسجيل الدخول المؤسسي (OIDC)",
  "topbar.signout": "تسجيل الخروج",
  "topbar.portal": "بوابة الموظفين",
  "topbar.quick_find": "انتقال سريع: فك قفل، RDP، واي فاي، منفذ…",
  "topbar.light": "فاتح",
  "topbar.dark": "داكن",
  "topbar.lang_toggle": "English",
  "rail.scope": "نطاق الصلاحية",
  "rail.none": "غير محدد",
  "group.Operations": "العمليات",
  "group.Identity & Policy": "الهوية والسياسات",
  "group.Fleet & Network": "الأجهزة والشبكة",
  "group.Governance": "الحوكمة والتدقيق",
  "nav.overview": "نظرة عامة",
  "nav.alerts": "التنبيهات",
  "nav.ops": "الدعم والأصول",
  "nav.hospital": "المنافذ و QR",
  "nav.advanced": "العمليات المتقدمة",
  "nav.directory": "الدليل النشط",
  "nav.review": "مراجعة الحسابات",
  "nav.security": "الأمان والسياسات",
  "nav.endpoints": "أجهزة الشبكة",
  "nav.infrastructure": "البنية التحتية",
  "nav.telemetry": "مراقبة السويتشات",
  "nav.activity": "سجل التدقيق",
  "nav.status": "حالة النظام",
  "guide.badge": "دليل",
  "guide.hide": "إخفاء الدليل",
  "guide.show": "طريقة الاستخدام",
  "tab.triage": "الفحص المباشر",
  "tab.apps": "التطبيقات والصيانة",
  "tab.security": "الأمان والسياسات",
  "tab.power": "الطاقة والاستعادة",
};

const AR_GUIDES: Record<string, PageGuideCopy> = {
  Overview: {
    summary: "ملخص مباشر لحالة الدليل النشط والتنبيهات وحركة السويتشات وآخر العمليات.",
    steps: [
      { label: "مراقبة المؤشرات", detail: "تابع الحسابات المقفلة والتنبيهات النشطة وحالة السويتشات بنظرة واحدة." },
      { label: "انتقال سريع", detail: "اضغط على أي قسم في القائمة الجانبية للتحكم بالمستخدمين أو الأجهزة أو الشبكة." },
      { label: "تحديث تلقائي", detail: "فعّل التحديث التلقائي لإبقاء رسوم حركة الشبكة محدّثة باستمرار." },
    ],
  },
  Alerts: {
    summary: "متابعة وحل تنبيهات الشبكة والمنافذ وحالة الأجهزة.",
    steps: [
      { label: "تصفية التنبيهات", detail: "تنقل بين التنبيهات النشطة والمفتوحة والمعتمدة والمحلولة." },
      { label: "الاعتماد والحل", detail: "اعتمد التنبيه أثناء المعالجة ثم أغلقه بعد حل المشكلة." },
      { label: "ضبط القواعد", detail: "عدّل حدود التنبيهات ومستوى الخطورة أو عطّل أي قاعدة من لوحة القواعد." },
    ],
  },
  Directory: {
    summary: "إدارة الوحدات التنظيمية (OUs) والمستخدمين والمجموعات وأجهزة الكمبيوتر في النطاق.",
    steps: [
      { label: "التصفح والبحث", detail: "افتح أي وحدة تنظيمية أو استخدم شريط البحث للعثور على أي مستخدم أو جهاز أو مجموعة." },
      { label: "إدارة المستخدمين", detail: "فك القفل، إعادة تعيين أو إجبار تغيير كلمة المرور، تعديل الملف وتقييد الأجهزة، وإدارة المجموعات." },
      { label: "إنشاء واستيراد جماعي", detail: "استخدم زر مستخدم جديد أو استيراد CSV الجماعي (مع تجربة قبل التنفيذ) أو إنشاء OU ومجموعة." },
      { label: "الأجهزة و LAPS", detail: "فعّل أو عطّل أو انقل أجهزة النطاق، واسترجع كلمة مرور LAPS المحلية مع تسجيل السبب." },
    ],
  },
  "Stale Account Review": {
    summary: "تعطيل الحسابات غير النشطة بأمان عبر موافقة مسؤول ثانٍ.",
    steps: [
      { label: "1. اختر المدة", detail: "حدد عدد أيام عدم النشاط (مثل 90 يوماً) مع إضافة هامش المزامنة تلقائياً." },
      { label: "2. إنشاء الخطة", detail: "اختر الحسابات المرشحة وأنشئ خطة مقفلة ببصمة رقمية." },
      { label: "3. موافقة مسؤول آخر", detail: "يسجل مسؤول ثانٍ الدخول ويوافق على الخطة لتنفيذ التعطيل بأمان." },
    ],
  },
  "Security & Policy": {
    summary: "مركز متكامل لصحة السيرفر (DC) وسياسات GPO والسكربتات المعتمدة والأمان.",
    steps: [
      { label: "إشارات التهديد وصحة DC", detail: "راقب الحسابات المقفلة والأجهزة المعزولة وحالة LDAPS والمزامنة وأدوار FSMO." },
      { label: "إدارة GPO", detail: "أنشئ سياسات GPO واربطها بالوحدات التنظيمية وتحكم بالتفعيل والإلزام (Enforced)." },
      { label: "السكربتات وصلاحية JIT", detail: "احفظ سكربتات PowerShell معتمدة لتشغيلها بضغطة زر، أو امنح صلاحية أدمن محلي مؤقتة تنتهي تلقائياً." },
      { label: "حظر التطبيقات و USB", detail: "احظر البرامج غير المصرح بها وافحص الشبكة، وأضف أجهزة USB المعتمدة للقائمة البيضاء." },
    ],
  },
  Endpoints: {
    summary: "تحكم كامل بجميع أجهزة ويندوز على الشبكة: الفحص المباشر، التطبيقات، الأمان، الطاقة، والصيانة المجدولة.",
    steps: [
      { label: "1. مزامنة أو إضافة الأجهزة", detail: "اضغط Sync from AD لاستيراد أجهزة النطاق تلقائياً أو أضف جهازاً بعنوان IP و MAC." },
      { label: "2. البحث والتصفية", detail: "ابحث بالاسم أو IP أو المستخدم، صفّ حسب القسم، أو استخدم Locate لتحديد جهاز أي موظف." },
      { label: "3. التحكم الفردي أو الجماعي", detail: "اختر جهازاً لفتح لوحة التحكم المقسمة إلى 4 تبويبات، أو حدد عدة أجهزة للتنفيذ الجماعي." },
      { label: "4. الصيانة المجدولة و RDP", detail: "افتح سطح المكتب البعيد بملف .rdp فوري أو جدول عمليات التحديث وإعادة التشغيل خارج أوقات العمل." },
    ],
  },
  Infrastructure: {
    summary: "فحص الشبكة واكتشاف الأجهزة الدخيلة، قياس سرعة DC والملفات، إعادة تشغيل منافذ السويتش، وإدارة DNS و DHCP.",
    steps: [
      { label: "فاحص الشبكة المحلية", detail: "أدخل نطاق الشبكة (CIDR) واضغط Scan LAN لاكتشاف الأجهزة المدارة أو الدخيلة." },
      { label: "فحص زمن الاستجابة", detail: "قس سرعة الاتصال بـ LDAP (636) أو خوادم الملفات SMB (445)." },
      { label: "إعادة تشغيل المنفذ", detail: "اطلب إعادة تشغيل منافذ Access فقط (منافذ Uplink محمية دائماً) مع موافقة مسؤول ثانٍ." },
      { label: "DNS و DHCP", detail: "أضف سجلات DNS الداخلية واحجز عناوين IP ثابتة مرتبطة بـ MAC." },
    ],
  },
  Telemetry: {
    summary: "مراقبة منافذ السويتشات ومخططات استهلاك السرعة (SNMPv3) وتصنيف المنافذ.",
    steps: [
      { label: "إضافة السويتشات", detail: "أنشئ ملفات SNMPv3 مشفرة من Credentials ثم أضف السويتشات." },
      { label: "تصنيف المنافذ", detail: "صنّف كل منفذ (access / uplink / server) لحماية الروابط الحساسة." },
      { label: "مراقبة السرعة", detail: "اختر أي منفذ لعرض رسم Mbps المباشر وتصدير البيانات بصيغة CSV." },
    ],
  },
  Activity: {
    summary: "سجل تدقيق غير قابل للتعديل لكل عملية تمت على المستخدمين والأجهزة والسويتشات.",
    steps: [
      { label: "تتبع كل إجراء", detail: "كل تغيير كلمة مرور أو قراءة LAPS أو إعادة تشغيل أو عزل جهاز مسجل بالمنفّذ والنتيجة." },
      { label: "تصدير التقارير", detail: "اضغط Export CSV لتحميل سجل التدقيق أو فعّل الإرسال إلى خادم Syslog." },
    ],
  },
  Status: {
    summary: "التحقق من حالة التكاملات الحية (LDAPS و WinRM و SNMP و Syslog) وصلاحيات جلستك الحالية.",
    steps: [
      { label: "حالة التكاملات", detail: "تأكد من وضع تشغيل كل خدمة (حية، تجريبية، أو غير مفعّلة)." },
      { label: "صلاحيات الجلسة", detail: "راجع جدول الصلاحيات لمعرفة الأدوات المتاحة لدورك الحالي." },
      { label: "صيانة فورية", detail: "شغّل تنظيف البيانات القديمة أو إرسال سجلات التدقيق يدوياً عند الحاجة." },
    ],
  },
  "Helpdesk & Ops": {
    summary: "مكتب عمليات تقنية المعلومات اليومي: تذاكر الدعم، الأصول وملصقات QR، حظر pfSense، نسخ إعدادات السويتش، ومراقبة شهادات SSL.",
    steps: [
      { label: "تذاكر الدعم الفني", detail: "سجّل بلاغات الأقسام واربطها بأي جهاز ثم حدّث حالتها إلى قيد التنفيذ أو محلولة." },
      { label: "الأصول والملصقات", detail: "أضف رقم الأصل والغرفة وتاريخ الضمان، واضغط Print Label لطباعة ملصق باركود و QR." },
      { label: "البوابة والسويتشات والطباعة", detail: "احظر الأجهزة الدخيلة على pfSense، واحفظ وقارن إعدادات السويتش، أو فرّغ طابور الطباعة العالق." },
      { label: "شهادات SSL والنسخ الاحتياطي", detail: "راقب صلاحية شهادات HTTPS/LDAPS الداخلية وحمّل نسخة احتياطية كاملة بصيغة JSON." },
    ],
  },
  "Switch Ports, NAS Backups & QR Scanner": {
    summary: "تحديد منفذ السويتش المتصل به أي جهاز، جدولة النسخ الاحتياطي التلقائي إلى NAS وملخص تسليم الوردية، والبحث السريع برمز QR.",
    steps: [
      { label: "البحث السريع بـ QR", detail: "امسح ملصق الأصل بالهاتف أو أدخل رقم الأصل لعرض الغرفة والضمان والـ IP ومنفذ السويتش." },
      { label: "جدول منافذ السويتش (Port-to-MAC)", detail: "اختر السويتش واضغط Poll Switch Ports ثم ابحث باسم أي جهاز أو IP أو MAC لمعرفة منفذه." },
      { label: "النسخ الاحتياطي وملخص الوردية", detail: "اضبط جدول النسخ التلقائي إلى خادم NAS وانسخ ملخص تسليم الوردية اليومي بضغطة زر." },
    ],
  },
  "Advanced Operations": {
    summary: "أدوات الأتمتة المتقدمة: جلسات RDP/VNC من المتصفح، إدارة التحديثات و CVE، خوادم Linux/macOS عبر SSH، التحكم بالـ VLAN و 802.1X، تحليل NetFlow، عزل EDR التلقائي، معالج التعيين والاستقالة، مزامنة Entra/Intune، الضمان التلقائي، خرائط الواي فاي، وشاشة NOC.",
    steps: [
      { label: "الأجهزة و Web-RDP و SSH", detail: "افتح جلسات RDP/VNC من المتصفح، افحص وادفع تحديثات CVE، وأدر خوادم Linux/macOS عبر SSH." },
      { label: "الشبكة و VLAN و NetFlow و EDR", detail: "غيّر VLAN و 802.1X لأي منفذ، راقب أكثر الأجهزة استهلاكاً للباندويث، واعزل التهديدات تلقائياً." },
      { label: "التعيين والسحابة والضمان", detail: "نفّذ معالج التعيين/الاستقالة بضغطة زر، زامن Entra ID/Intune، واستعلم تلقائياً عن ضمان Dell/HP/Lenovo." },
      { label: "خرائط الواي فاي وشاشة NOC", detail: "راقب نقاط الوصول والتداخل اللاسلكي لكل طابق أو افتح شاشة العمليات المركزية NOC TV." },
    ],
  },
};

type UiContextValue = {
  theme: Theme;
  lang: Lang;
  toggleTheme: () => void;
  toggleLang: () => void;
  t: (key: string, fallback?: string) => string;
  guideFor: (title: string, fallback: PageGuideCopy) => PageGuideCopy;
};

const UiContext = createContext<UiContextValue>({
  theme: "dark",
  lang: "en",
  toggleTheme: () => undefined,
  toggleLang: () => undefined,
  t: (key, fallback) => EN[key] ?? fallback ?? key,
  guideFor: (_title, fallback) => fallback,
});

function readStorage<T extends string>(key: string, allowed: readonly T[], fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key) as T | null;
    if (raw && allowed.includes(raw)) {
      return raw;
    }
  } catch {
    // Ignore storage errors in restricted environments.
  }
  return fallback;
}

export function UiProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => readStorage("adnms_theme", ["dark", "light"], "dark"));
  const [lang, setLang] = useState<Lang>(() => readStorage("adnms_lang", ["en", "ar"], "en"));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem("adnms_theme", theme);
    } catch {
      // Ignore
    }
  }, [theme]);

  useEffect(() => {
    document.documentElement.lang = lang;
    document.documentElement.dir = lang === "ar" ? "rtl" : "ltr";
    try {
      window.localStorage.setItem("adnms_lang", lang);
    } catch {
      // Ignore
    }
  }, [lang]);

  const value: UiContextValue = {
    theme,
    lang,
    toggleTheme: () => setTheme((cur) => (cur === "dark" ? "light" : "dark")),
    toggleLang: () => setLang((cur) => (cur === "en" ? "ar" : "en")),
    t: (key, fallback) => (lang === "ar" ? AR[key] : EN[key]) ?? EN[key] ?? fallback ?? key,
    guideFor: (title, fallback) => (lang === "ar" && AR_GUIDES[title] ? AR_GUIDES[title] : fallback),
  };

  return <UiContext.Provider value={value}>{children}</UiContext.Provider>;
}

export function useUi() {
  return useContext(UiContext);
}
