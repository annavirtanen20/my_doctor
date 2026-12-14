"use client";

import React, { useEffect, useState } from "react";
import {
  API_BASE,
  APP_NAME,
  apiFetch,
  MedicalDoc,
  MedicationItem,
  ProfileData,
  TrendSeries,
} from "@/lib/api";
import { ApiKeyModal, LlmSettingsState } from "@/components/ApiKeyModal";
import { BiomarkerCard } from "@/components/BiomarkerCard";
import { ConsiliumView } from "@/components/ConsiliumView";
import {
  CheckCircleIcon,
  CopyIcon,
  FileMedicalIcon,
  PillIcon,
  ShieldCheckIcon,
  SparklesIcon,
  StethoscopeIcon,
  TrashIcon,
  UploadCloudIcon,
} from "@/components/Icons";

const DEMO_INVITRO_TEXT = `ООО "ИНВИТРО"
ИНЗ: 984512309
Пациент: Иванова Мария Сергеевна
Дата рождения: 14.05.1988
Телефон: +7 (916) 555-12-34
Адрес: г. Москва, ул. Профсоюзная, д. 42, кв. 15
Дата взятия: 10.12.2026

Гемоглобин: 114 г/л (референс 117 - 155)
Ферритин: 8.4 нг/мл (референс 15.0 - 150.0)
ТТГ: 5.8 мЕд/л (референс 0.4 - 4.0)
Т4 свободный: 12.1 пмоль/л (референс 9.0 - 19.05)
25-OH витамин D: 37.4 нмоль/л (референс 75.0 - 250.0)
С-реактивный белок: 1.2 мг/л (референс 0.0 - 5.0)
Глюкоза: 4.9 ммоль/л (референс 4.1 - 5.9)`;

type TabKey = "records" | "profile" | "consilium" | "doctor";

export default function HomePage() {
  const [accountId, setAccountId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabKey>("records");
  const [toast, setToast] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [apiKeyModalOpen, setApiKeyModalOpen] = useState(false);
  const [llmConfigured, setLlmConfigured] = useState(false);

  // Profile state (structured UX)
  const [birthYear, setBirthYear] = useState<string>("1988");
  const [sex, setSex] = useState<"female" | "male" | "other">("female");
  const [bloodType, setBloodType] = useState<string>("O(I) Rh+");
  const [heightCm, setHeightCm] = useState<string>("166");
  const [weightKg, setWeightKg] = useState<string>("62");
  const [chronicList, setChronicList] = useState<string[]>([
    "Аутоиммунный тиреоидит",
    "Хронический гастрит",
  ]);
  const [newChronic, setNewChronic] = useState("");
  const [allergyList, setAllergyList] = useState<string[]>(["Амоксициллин (сыпь)"]);
  const [newAllergy, setNewAllergy] = useState("");
  const [medications, setMedications] = useState<MedicationItem[]>([
    { name: "Эутирокс", dosage: "50 мкг", schedule: "утром натощак" },
  ]);
  const [profile, setProfile] = useState<ProfileData | null>(null);

  // Documents & Trends state
  const [documents, setDocuments] = useState<MedicalDoc[]>([]);
  const [trends, setTrends] = useState<TrendSeries[]>([]);
  const [bioFilter, setBioFilter] = useState<"all" | "abnormal">("all");
  const [rawPasteText, setRawPasteText] = useState<string>("");
  const [showPasteBox, setShowPasteBox] = useState<boolean>(false);
  const [dragActive, setDragActive] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);

  // Doctor share link state
  const [shareInfo, setShareInfo] = useState<{
    token: string;
    expires_at: string;
    share_path: string;
  } | null>(null);
  const [copiedDoctorUrl, setCopiedDoctorUrl] = useState(false);

  function showToast(type: "ok" | "err", text: string) {
    setToast({ type, text });
  }

  useEffect(() => {
    let stored = window.localStorage.getItem("zeropii_account_id");
    if (!stored) {
      stored = crypto.randomUUID();
      window.localStorage.setItem("zeropii_account_id", stored);
    }
    setAccountId(stored);
    void refreshAll(stored);
    apiFetch<LlmSettingsState>("/settings/llm")
      .then((s) => setLlmConfigured(s.openrouter_configured))
      .catch(() => {});
  }, []);

  async function refreshAll(accId: string) {
    try {
      const docs = await apiFetch<MedicalDoc[]>(`/documents/${accId}`);
      setDocuments(docs);
      const tr = await apiFetch<{ series: TrendSeries[] }>(
        `/biomarkers/${accId}/trends`
      );
      setTrends(tr.series);
      try {
        const prof = await apiFetch<ProfileData>(`/profile/${accId}`);
        setProfile(prof);
        if (prof.birth_year) setBirthYear(String(prof.birth_year));
        if (prof.sex) setSex(prof.sex);
        if (prof.blood_type) setBloodType(prof.blood_type);
        if (prof.height_cm) setHeightCm(String(prof.height_cm));
        if (prof.weight_kg) setWeightKg(String(prof.weight_kg));
        setChronicList(prof.chronic_conditions || []);
        setAllergyList(prof.allergies || []);
        if (prof.current_medications?.length) {
          setMedications(prof.current_medications);
        }
      } catch {
        // Profile will be created on first save/upload
      }
    } catch {
      // Backend might be starting up
    }
  }

  async function processFile(file: File) {
    if (!accountId) return;
    setUploading(true);
    setToast(null);
    try {
      const fd = new FormData();
      fd.append("account_id", accountId);
      fd.append("doc_type", "lab_report");
      fd.append("file", file);
      const doc = await apiFetch<MedicalDoc>("/documents/upload", {
        method: "POST",
        body: fd,
      });
      showToast(
        "ok",
        `Бланк загружен! В оперативной памяти выжжено полей ПДн: ${doc.pii_redacted_count}. Извлечено биомаркеров: ${doc.biomarkers.length}.`
      );
      await refreshAll(accountId);
    } catch (err: any) {
      showToast("err", `Ошибка загрузки файла: ${err.message}`);
    } finally {
      setUploading(false);
    }
  }

  function handleFileInput(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (file) void processFile(file);
    e.target.value = "";
  }

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0];
    if (file) void processFile(file);
  }

  async function handleIngestText(textToLoad: string, titleLabel: string) {
    if (!textToLoad.trim() || !accountId) return;
    setUploading(true);
    setToast(null);
    try {
      const doc = await apiFetch<MedicalDoc>("/documents/ingest-text", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          title: titleLabel,
          doc_type: "lab_report",
          raw_text: textToLoad,
        }),
      });
      setRawPasteText("");
      setShowPasteBox(false);
      showToast(
        "ok",
        `Готово! Автоматически скрыто полей ПДн: ${doc.pii_redacted_count}. Распознано и приведено к единым единицам показателей: ${doc.biomarkers.length}.`
      );
      await refreshAll(accountId);
    } catch (err: any) {
      showToast("err", `Ошибка распознавания: ${err.message}`);
    } finally {
      setUploading(false);
    }
  }

  async function handleConfirmBiomarker(docId: string, biomarkerId: string) {
    try {
      await apiFetch(`/documents/${docId}/confirm`, {
        method: "POST",
        body: JSON.stringify({
          items: [{ biomarker_id: biomarkerId, confirmed: true }],
        }),
      });
      showToast("ok", "Значение биомаркера подтверждено.");
      await refreshAll(accountId);
    } catch (err: any) {
      showToast("err", `Не удалось подтвердить: ${err.message}`);
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    setToast(null);
    try {
      const saved = await apiFetch<ProfileData>("/profile", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          birth_year: birthYear ? Number(birthYear) : null,
          sex,
          blood_type: bloodType || null,
          height_cm: heightCm ? Number(heightCm) : null,
          weight_kg: weightKg ? Number(weightKg) : null,
          chronic_conditions: chronicList,
          allergies: allergyList,
          surgeries: [],
          current_medications: medications.filter((m) => m.name.trim()),
          family_history: [],
        }),
      });
      setProfile(saved);
      showToast("ok", "Анонимный профиль и аптечка сохранены (без ФИО и паспорта).");
    } catch (err: any) {
      showToast("err", `Ошибка сохранения профиля: ${err.message}`);
    }
  }

  async function handleCreateDoctorLink(ttlMinutes: number) {
    setToast(null);
    try {
      if (!profile) {
        await apiFetch("/profile", {
          method: "POST",
          body: JSON.stringify({
            account_id: accountId,
            birth_year: birthYear ? Number(birthYear) : null,
            sex,
            chronic_conditions: chronicList,
            allergies: allergyList,
            current_medications: medications.filter((m) => m.name.trim()),
          }),
        });
      }
      const res = await apiFetch<{
        token: string;
        expires_at: string;
        share_path: string;
      }>("/doctor-share", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          mode: "doctor_view",
          ttl_minutes: ttlMinutes,
        }),
      });
      setShareInfo(res);
      showToast("ok", "Временная ссылка для врача создана.");
    } catch (err: any) {
      showToast("err", `Ошибка создания ссылки: ${err.message}`);
    }
  }

  async function handleCopyDoctorUrl() {
    if (!shareInfo || typeof window === "undefined") return;
    try {
      await navigator.clipboard.writeText(
        `${window.location.origin}${shareInfo.share_path}`
      );
      setCopiedDoctorUrl(true);
      setTimeout(() => setCopiedDoctorUrl(false), 2000);
    } catch {
      // ignore
    }
  }

  async function handleRevokeLink() {
    if (!shareInfo) return;
    await apiFetch(`/doctor-share/${shareInfo.token}`, { method: "DELETE" });
    setShareInfo(null);
    showToast("ok", "Временный доступ для врача немедленно отозван.");
  }

  async function handleDeleteEverything() {
    if (
      !window.confirm(
        "Безвозвратно удалить все ваши анализы, профиль и историю консилиумов?"
      )
    )
      return;
    try {
      await apiFetch(`/account/${accountId}`, { method: "DELETE" });
    } catch {
      // ignore
    }
    const fresh = crypto.randomUUID();
    window.localStorage.setItem("zeropii_account_id", fresh);
    setAccountId(fresh);
    setDocuments([]);
    setTrends([]);
    setProfile(null);
    setShareInfo(null);
    showToast("ok", "Все данные безвозвратно удалены. Создан новый чистый ключ.");
  }

  const totalPiiRedacted = documents.reduce(
    (sum, d) => sum + (d.pii_redacted_count || 0),
    0
  );
  const abnormalCount = trends.filter(
    (t) => t.points[t.points.length - 1]?.status !== "normal"
  ).length;
  const visibleTrends =
    bioFilter === "abnormal"
      ? trends.filter((t) => t.points[t.points.length - 1]?.status !== "normal")
      : trends;

  const navItems: {
    key: TabKey;
    label: string;
    shortLabel: string;
    Icon: React.FC<{ className?: string }>;
  }[] = [
    { key: "records", label: "Медкарта", shortLabel: "Карта", Icon: FileMedicalIcon },
    { key: "profile", label: "Хроника и Аптечка", shortLabel: "Аптечка", Icon: PillIcon },
    { key: "consilium", label: "ИИ-Консилиум", shortLabel: "Консилиум", Icon: SparklesIcon },
    { key: "doctor", label: "Для врача", shortLabel: "Врачу", Icon: StethoscopeIcon },
  ];

  return (
    <div className="min-h-screen pb-24 md:pb-12">
      {/* Top Calm Medical Header */}
      <div className="bg-gradient-to-b from-teal-900 via-teal-800 to-teal-800/95 text-white">
        <div className="max-w-5xl mx-auto px-4 pt-6 pb-8 sm:pt-8 sm:pb-10">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="w-11 h-11 rounded-2xl bg-white/15 backdrop-blur border border-white/20 flex items-center justify-center font-bold text-xl shadow-sm">
                +
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <h1 className="text-2xl font-bold tracking-tight">{APP_NAME}</h1>
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold bg-emerald-400/20 text-emerald-100 border border-emerald-300/30 px-2.5 py-0.5 rounded-full">
                    <ShieldCheckIcon className="w-3.5 h-3.5" />
                    Zero-PII • Без ФИО
                  </span>
                  <button
                    type="button"
                    onClick={() => setApiKeyModalOpen(true)}
                    className={`inline-flex items-center gap-1.5 text-[11px] font-semibold px-2.5 py-0.5 rounded-full border transition ${
                      llmConfigured
                        ? "bg-emerald-500/25 text-emerald-50 border-emerald-300/40 hover:bg-emerald-500/35"
                        : "bg-amber-400/25 text-amber-100 border-amber-300/50 hover:bg-amber-400/35"
                    }`}
                  >
                    <span
                      className={`w-2 h-2 rounded-full ${
                        llmConfigured ? "bg-emerald-300" : "bg-amber-300"
                      }`}
                    />
                    {llmConfigured ? "OpenRouter подключён" : "Ввести ключ OpenRouter"}
                  </button>
                </div>
                <p className="text-xs sm:text-sm text-teal-100/90 mt-0.5">
                  Анонимная медкарта, выжимка на 1 лист для врача и консилиум 3 ИИ-моделей
                </p>
              </div>
            </div>

            {/* Desktop Navigation */}
            <nav className="hidden md:flex items-center gap-1.5 bg-teal-950/35 p-1.5 rounded-2xl border border-white/10">
              {navItems.map(({ key, label, Icon }) => (
                <button
                  key={key}
                  onClick={() => setActiveTab(key)}
                  className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-semibold transition ${
                    activeTab === key
                      ? "bg-white text-teal-950 shadow-sm"
                      : "text-teal-100 hover:bg-white/10"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  <span>{label}</span>
                </button>
              ))}
            </nav>
          </div>

          {/* Quick Health Summary Strip */}
          <div className="grid grid-cols-3 gap-2.5 sm:gap-4 mt-6">
            <div className="rounded-2xl bg-white/10 backdrop-blur border border-white/15 px-3.5 py-3">
              <div className="text-[11px] text-teal-100/80">Документов в карте</div>
              <div className="text-lg sm:text-xl font-bold mt-0.5">{documents.length}</div>
            </div>
            <div className="rounded-2xl bg-white/10 backdrop-blur border border-white/15 px-3.5 py-3">
              <div className="text-[11px] text-teal-100/80">Отклонений на контроле</div>
              <div className="text-lg sm:text-xl font-bold mt-0.5">
                {abnormalCount}
                <span className="text-xs font-normal text-teal-200 ml-1">
                  из {trends.length}
                </span>
              </div>
            </div>
            <div className="rounded-2xl bg-white/10 backdrop-blur border border-white/15 px-3.5 py-3">
              <div className="text-[11px] text-teal-100/80">Выжжено полей ПДн</div>
              <div className="text-lg sm:text-xl font-bold mt-0.5 flex items-center gap-1.5">
                <span>{totalPiiRedacted}</span>
                <span className="hidden sm:inline text-[11px] font-medium text-emerald-200">
                  защищено
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Main Content Container */}
      <main className="max-w-5xl mx-auto px-4 -mt-4 space-y-6">
        {/* Toast Banner */}
        {toast && (
          <div
            className={`flex items-center justify-between gap-3 p-4 rounded-2xl border shadow-sm text-sm ${
              toast.type === "ok"
                ? "bg-emerald-50 border-emerald-200 text-emerald-950"
                : "bg-rose-50 border-rose-200 text-rose-950"
            }`}
          >
            <div className="flex items-center gap-2.5">
              <CheckCircleIcon
                className={`w-5 h-5 shrink-0 ${
                  toast.type === "ok" ? "text-emerald-600" : "text-rose-600"
                }`}
              />
              <span>{toast.text}</span>
            </div>
            <button
              type="button"
              onClick={() => setToast(null)}
              className="text-xs font-semibold opacity-60 hover:opacity-100 px-2 py-1"
            >
              ✕
            </button>
          </div>
        )}

        {/* TAB 1: MEDICAL RECORDS & ZERO-PII UPLOAD */}
        {activeTab === "records" && (
          <div className="space-y-6">
            {/* Drag & Drop Zero-PII Upload Card */}
            <section
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
              className={`bg-white rounded-3xl p-5 sm:p-7 border-2 border-dashed transition-all shadow-sm ${
                dragActive
                  ? "border-teal-600 bg-teal-50/40 scale-[1.01]"
                  : "border-slate-200 hover:border-teal-400/70"
              }`}
            >
              <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-5">
                <div className="flex items-start gap-4">
                  <div className="w-12 h-12 rounded-2xl bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
                    <UploadCloudIcon className="w-6 h-6" />
                  </div>
                  <div>
                    <h2 className="text-lg font-bold text-slate-900">
                      Перетащите PDF-бланк анализа или выберите файл
                    </h2>
                    <p className="text-sm text-slate-600 mt-1 max-w-xl">
                      Поддерживаются бланки Инвитро, Гемотеста, Хеликса, KDL и врачебные выписки. ФИО, телефон, адрес и номер заказа вырезаются в оперативной памяти до сохранения.
                    </p>
                  </div>
                </div>
              </div>

              <div className="mt-5 flex flex-wrap items-center gap-3">
                <label className="cursor-pointer inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 shadow-sm transition">
                  <UploadCloudIcon className="w-4 h-4" />
                  <span>{uploading ? "Очищаем и разбираем..." : "Загрузить PDF"}</span>
                  <input
                    type="file"
                    accept=".pdf,.txt"
                    onChange={handleFileInput}
                    disabled={uploading}
                    className="hidden"
                  />
                </label>

                <button
                  type="button"
                  disabled={uploading}
                  onClick={() =>
                    handleIngestText(
                      DEMO_INVITRO_TEXT,
                      "Демо-бланк Инвитро (с тестовым ФИО)"
                    )
                  }
                  className="px-4 py-2.5 rounded-xl bg-emerald-50 text-emerald-900 border border-emerald-200 text-sm font-semibold hover:bg-emerald-100 transition"
                >
                  Попробовать на демо-бланке Инвитро
                </button>

                <button
                  type="button"
                  onClick={() => setShowPasteBox((v) => !v)}
                  className="px-4 py-2.5 rounded-xl bg-slate-100 text-slate-700 text-sm font-medium hover:bg-slate-200 transition"
                >
                  {showPasteBox ? "Скрыть ввод текста" : "Вставить текст вручную"}
                </button>
              </div>

              {showPasteBox && (
                <div className="mt-4 pt-4 border-t border-slate-100">
                  <textarea
                    rows={4}
                    value={rawPasteText}
                    onChange={(e) => setRawPasteText(e.target.value)}
                    placeholder="Вставьте текст результата анализа или заключения УЗИ/МРТ..."
                    className="w-full rounded-2xl border border-slate-300 px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-teal-600"
                  />
                  <button
                    type="button"
                    disabled={uploading || !rawPasteText.trim()}
                    onClick={() =>
                      handleIngestText(rawPasteText, "Текстовая выписка / анализ")
                    }
                    className="mt-2.5 px-5 py-2 rounded-xl bg-slate-900 text-white text-sm font-semibold disabled:opacity-40"
                  >
                    Обезличить и добавить в карту
                  </button>
                </div>
              )}
            </section>

            {/* Biomarker Visual Cards */}
            {trends.length > 0 && (
              <section className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h3 className="text-lg font-bold text-slate-900">
                      Показатели и шкала нормы
                    </h3>
                    <p className="text-xs text-slate-500">
                      Единицы разных лабораторий автоматически приведены к единому стандарту
                    </p>
                  </div>
                  <div className="inline-flex rounded-xl bg-white border border-slate-200 p-1 text-xs font-semibold">
                    <button
                      type="button"
                      onClick={() => setBioFilter("all")}
                      className={`px-3 py-1.5 rounded-lg transition ${
                        bioFilter === "all"
                          ? "bg-teal-700 text-white"
                          : "text-slate-600 hover:text-slate-900"
                      }`}
                    >
                      Все ({trends.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setBioFilter("abnormal")}
                      className={`px-3 py-1.5 rounded-lg transition ${
                        bioFilter === "abnormal"
                          ? "bg-amber-500 text-white"
                          : "text-slate-600 hover:text-slate-900"
                      }`}
                    >
                      Отклонения ({abnormalCount})
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
                  {visibleTrends.map((series) => (
                    <BiomarkerCard key={series.code} series={series} />
                  ))}
                </div>
              </section>
            )}

            {/* Documents Timeline */}
            <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-base font-bold text-slate-900">
                  Загруженные документы ({documents.length})
                </h3>
                {documents.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setActiveTab("consilium")}
                    className="text-xs font-semibold text-teal-700 hover:text-teal-900"
                  >
                    Перейти к ИИ-консилиуму →
                  </button>
                )}
              </div>

              {documents.length === 0 ? (
                <div className="text-center py-8 px-4 rounded-2xl bg-slate-50 border border-slate-100">
                  <p className="text-sm font-medium text-slate-700">
                    Ваша анонимная медкарта пока пуста
                  </p>
                  <p className="text-xs text-slate-500 mt-1">
                    Загрузите свой PDF из лаборатории или нажмите «Попробовать на демо-бланке Инвитро» выше, чтобы за 2 секунды увидеть авто-удаление ФИО и шкалы биомаркеров.
                  </p>
                </div>
              ) : (
                <div className="space-y-3.5">
                  {documents.map((doc) => (
                    <div
                      key={doc.id}
                      className="rounded-2xl border border-slate-200 p-4 bg-slate-50/40 hover:bg-white transition"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-slate-900 text-sm">
                            {doc.title}
                          </span>
                          {doc.lab_name && (
                            <span className="text-xs bg-white border border-slate-200 px-2.5 py-0.5 rounded-full text-slate-700 font-medium">
                              {doc.lab_name}
                            </span>
                          )}
                          <span className="text-xs text-slate-500">{doc.doc_date}</span>
                        </div>
                        <span className="inline-flex items-center gap-1 text-xs bg-emerald-50 text-emerald-800 border border-emerald-200 px-2.5 py-0.5 rounded-full font-semibold">
                          <ShieldCheckIcon className="w-3.5 h-3.5" />
                          Удалено ПДн: {doc.pii_redacted_count}
                        </span>
                      </div>

                      {doc.biomarkers.some((b) => b.needs_confirmation) && (
                        <div className="mt-3 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-950 space-y-2">
                          <div className="font-bold">
                            Пожалуйста, подтвердите распознанные цифры:
                          </div>
                          {doc.biomarkers
                            .filter((b) => b.needs_confirmation)
                            .map((b) => (
                              <div
                                key={b.id}
                                className="flex items-center justify-between gap-2 bg-white/80 rounded-lg px-3 py-2"
                              >
                                <span>
                                  {b.display_name}: <b>{b.raw_value}</b> {b.raw_unit}
                                </span>
                                <button
                                  onClick={() => handleConfirmBiomarker(doc.id, b.id)}
                                  className="px-3 py-1 rounded-lg bg-amber-700 text-white font-semibold hover:bg-amber-800"
                                >
                                  Всё верно
                                </button>
                              </div>
                            ))}
                        </div>
                      )}

                      <details className="mt-3 text-xs text-slate-600">
                        <summary className="cursor-pointer font-semibold text-teal-800 select-none">
                          Проверить очищенный текст документа (убедиться, что ФИО нет)
                        </summary>
                        <pre className="mt-2 p-3.5 bg-white border border-slate-200 rounded-xl whitespace-pre-wrap font-mono text-xs text-slate-700 leading-relaxed">
                          {doc.scrubbed_text_preview}
                        </pre>
                      </details>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}

        {/* TAB 2: STRUCTURED PROFILE & MEDICATION BUILDER */}
        {activeTab === "profile" && (
          <form
            onSubmit={handleSaveProfile}
            className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-6"
          >
            <div>
              <h2 className="text-lg font-bold text-slate-900">
                Анонимный профиль, хроника и аптечка
              </h2>
              <p className="text-sm text-slate-600 mt-1">
                Без ФИО и паспорта. Консилиум использует эти данные для проверки опасных лекарственных сочетаний, а врач увидит их на одном экране.
              </p>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3.5">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Год рождения
                </label>
                <input
                  type="number"
                  value={birthYear}
                  onChange={(e) => setBirthYear(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Пол
                </label>
                <select
                  value={sex}
                  onChange={(e) => setSex(e.target.value as any)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm bg-white"
                >
                  <option value="female">Женский</option>
                  <option value="male">Мужской</option>
                  <option value="other">Другой</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Группа крови
                </label>
                <input
                  type="text"
                  value={bloodType}
                  onChange={(e) => setBloodType(e.target.value)}
                  placeholder="O(I) Rh+"
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Рост (см)
                </label>
                <input
                  type="number"
                  value={heightCm}
                  onChange={(e) => setHeightCm(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Вес (кг)
                </label>
                <input
                  type="number"
                  value={weightKg}
                  onChange={(e) => setWeightKg(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </div>

            {/* Chronic Conditions Tags */}
            <div className="space-y-2">
              <label className="block text-xs font-semibold text-slate-700">
                Хронические заболевания и состояния
              </label>
              <div className="flex flex-wrap gap-2">
                {chronicList.map((item, idx) => (
                  <span
                    key={idx}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-slate-100 text-slate-800 text-xs font-medium"
                  >
                    {item}
                    <button
                      type="button"
                      onClick={() =>
                        setChronicList((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="text-slate-400 hover:text-rose-600"
                    >
                      ✕
                    </button>
                  </span>
                ))}
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={newChronic}
                  onChange={(e) => setNewChronic(e.target.value)}
                  placeholder="Добавить состояние (например: Мигрень, Гипертония)..."
                  className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (newChronic.trim()) {
                      setChronicList((prev) => [...prev, newChronic.trim()]);
                      setNewChronic("");
                    }
                  }}
                  className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold"
                >
                  + Добавить
                </button>
              </div>
            </div>

            {/* Allergies Tags */}
            <div className="space-y-2">
              <label className="block text-xs font-semibold text-rose-800">
                Аллергии и лекарственная непереносимость (выделяются красным для врача)
              </label>
              <div className="flex flex-wrap gap-2">
                {allergyList.map((item, idx) => (
                  <span
                    key={idx}
                    className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-rose-50 border border-rose-200 text-rose-900 text-xs font-semibold"
                  >
                    {item}
                    <button
                      type="button"
                      onClick={() =>
                        setAllergyList((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="text-rose-400 hover:text-rose-700"
                    >
                      ✕
                    </button>
                  </span>
                ))}
              </div>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={newAllergy}
                  onChange={(e) => setNewAllergy(e.target.value)}
                  placeholder="Добавить аллергию (например: Пенициллин, Лидокаин)..."
                  className="flex-1 rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (newAllergy.trim()) {
                      setAllergyList((prev) => [...prev, newAllergy.trim()]);
                      setNewAllergy("");
                    }
                  }}
                  className="px-4 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-900 border border-rose-200 text-xs font-semibold"
                >
                  + Добавить
                </button>
              </div>
            </div>

            {/* Structured Medications Builder */}
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold text-slate-700">
                  Постоянно принимаемые лекарства и добавки
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setMedications((prev) => [
                      ...prev,
                      { name: "", dosage: "", schedule: "" },
                    ])
                  }
                  className="text-xs font-semibold text-teal-700 hover:text-teal-900"
                >
                  + Добавить препарат
                </button>
              </div>
              <div className="space-y-2">
                {medications.map((med, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-3 rounded-2xl bg-slate-50 border border-slate-200/80"
                  >
                    <input
                      type="text"
                      value={med.name}
                      onChange={(e) =>
                        setMedications((prev) =>
                          prev.map((m, i) =>
                            i === idx ? { ...m, name: e.target.value } : m
                          )
                        )
                      }
                      placeholder="Препарат (например: Эликвис)"
                      className="sm:col-span-4 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-sm"
                    />
                    <input
                      type="text"
                      value={med.dosage}
                      onChange={(e) =>
                        setMedications((prev) =>
                          prev.map((m, i) =>
                            i === idx ? { ...m, dosage: e.target.value } : m
                          )
                        )
                      }
                      placeholder="Дозировка (5 мг)"
                      className="sm:col-span-3 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-sm"
                    />
                    <input
                      type="text"
                      value={med.schedule}
                      onChange={(e) =>
                        setMedications((prev) =>
                          prev.map((m, i) =>
                            i === idx ? { ...m, schedule: e.target.value } : m
                          )
                        )
                      }
                      placeholder="Режим (утром натощак)"
                      className="sm:col-span-4 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-sm"
                    />
                    <button
                      type="button"
                      onClick={() =>
                        setMedications((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="sm:col-span-1 flex items-center justify-center rounded-xl text-slate-400 hover:text-rose-600 hover:bg-rose-50 py-1.5"
                      title="Удалить препарат"
                    >
                      <TrashIcon className="w-4 h-4" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <button
              type="submit"
              className="w-full sm:w-auto px-6 py-3 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 shadow-sm transition"
            >
              Сохранить профиль здоровья
            </button>
          </form>
        )}

        {/* TAB 3: MULTI-MODEL CONSILIUM */}
        {activeTab === "consilium" && (
          <ConsiliumView
            accountId={accountId}
            hasDocuments={documents.length > 0}
            onGoToDoctorView={() => setActiveTab("doctor")}
          />
        )}

        {/* TAB 4: DOCTOR VIEW & PRIVACY VAULT */}
        {activeTab === "doctor" && (
          <div className="space-y-6">
            <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-5">
              <div className="flex items-start gap-3.5">
                <div className="w-11 h-11 rounded-2xl bg-teal-50 text-teal-700 flex items-center justify-center shrink-0">
                  <StethoscopeIcon className="w-6 h-6" />
                </div>
                <div>
                  <h2 className="text-lg font-bold text-slate-900">
                    Одностраничная сводка для врача (Doctor View / ICE)
                  </h2>
                  <p className="text-sm text-slate-600 mt-1 leading-relaxed">
                    Открывается у врача в браузере без регистрации за 5 секунд и идеально печатается на 1 лист A4. Врачу показываются только объективные факты вашей карты (аллергии, таблетки, динамика анализов) — без подсказок ИИ.
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap gap-3">
                <button
                  type="button"
                  onClick={() => handleCreateDoctorLink(30)}
                  className="px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 shadow-sm transition"
                >
                  Создать доступ на 30 минут (на приём)
                </button>
                <button
                  type="button"
                  onClick={() => handleCreateDoctorLink(1440)}
                  className="px-5 py-2.5 rounded-xl bg-slate-100 text-slate-800 border border-slate-200 text-sm font-semibold hover:bg-slate-200 transition"
                >
                  Создать доступ на 24 часа
                </button>
              </div>

              {shareInfo && (
                <div className="p-5 rounded-2xl bg-emerald-50/70 border border-emerald-200 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-bold text-emerald-950">
                      Временная ссылка активна
                    </span>
                    <span className="text-xs text-emerald-800">
                      До {new Date(shareInfo.expires_at).toLocaleString("ru-RU")}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-2.5">
                    <a
                      href={shareInfo.share_path}
                      target="_blank"
                      rel="noreferrer"
                      className="px-4 py-2 rounded-xl bg-teal-700 text-white text-xs font-semibold hover:bg-teal-800"
                    >
                      Открыть лист врача / Печать PDF ↗
                    </a>
                    <button
                      type="button"
                      onClick={handleCopyDoctorUrl}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <CopyIcon className="w-3.5 h-3.5" />
                      {copiedDoctorUrl ? "Скопировано!" : "Копировать ссылку"}
                    </button>
                    <button
                      type="button"
                      onClick={handleRevokeLink}
                      className="px-3.5 py-2 rounded-xl bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700"
                    >
                      Отозвать сейчас
                    </button>
                  </div>
                </div>
              )}
            </section>

            {/* Privacy Control Card */}
            <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-4">
              <div className="flex items-center gap-2.5">
                <ShieldCheckIcon className="w-5 h-5 text-teal-700" />
                <h3 className="text-base font-bold text-slate-900">
                  Контроль приватности и ваши данные
                </h3>
              </div>
              <p className="text-xs text-slate-600">
                Ваш анонимный идентификатор сейфа:{" "}
                <code className="font-mono bg-slate-100 px-2 py-0.5 rounded text-slate-800">
                  {accountId}
                </code>
              </p>
              <div className="flex flex-wrap gap-3">
                <a
                  href={`${API_BASE}/account/${accountId}/export`}
                  target="_blank"
                  rel="noreferrer"
                  className="px-4 py-2.5 rounded-xl bg-slate-100 border border-slate-200 text-slate-800 text-xs font-semibold hover:bg-slate-200"
                >
                  Скачать весь архив (JSON)
                </a>
                <button
                  type="button"
                  onClick={handleDeleteEverything}
                  className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-semibold hover:bg-rose-100"
                >
                  <TrashIcon className="w-4 h-4" />
                  Удалить аккаунт и все файлы навсегда
                </button>
              </div>
            </section>
          </div>
        )}
      </main>

      {/* OpenRouter API Key Modal */}
      <ApiKeyModal
        open={apiKeyModalOpen}
        onClose={() => setApiKeyModalOpen(false)}
        onUpdated={(next) => {
          setLlmConfigured(next.openrouter_configured);
          showToast(
            "ok",
            next.openrouter_configured
              ? `Ключ OpenRouter сохранён (${next.key_masked}). Живой ИИ-консилиум из 3 моделей активирован!`
              : "Ключ удалён. Включён демо-режим."
          );
        }}
      />

      {/* Mobile Bottom Navigation Bar (PWA / Telegram Mini App) */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 z-40 bg-white/95 backdrop-blur border-t border-slate-200 px-2 py-1.5">
        <div className="grid grid-cols-4 gap-1 max-w-md mx-auto">
          {navItems.map(({ key, shortLabel, Icon }) => {
            const active = activeTab === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setActiveTab(key)}
                className={`flex flex-col items-center justify-center py-1.5 rounded-xl transition ${
                  active ? "text-teal-700 bg-teal-50/80" : "text-slate-500"
                }`}
              >
                <Icon className="w-5 h-5" />
                <span className="text-[10px] font-semibold mt-0.5">
                  {shortLabel}
                </span>
              </button>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
