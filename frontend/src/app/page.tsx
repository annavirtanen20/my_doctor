"use client";

import React, { useEffect, useRef, useState } from "react";
import {
  APP_NAME,
  apiErrorMessage,
  apiFetch,
  docKindLabel,
  isConclusionDoc,
  MedicalDoc,
  MedicationItem,
  ProfileData,
  AnswerStatus,
  AnswerStatusInput,
  TrendSeries,
} from "@/lib/api";
import { BiomarkerCard } from "@/components/BiomarkerCard";
import { BiomarkerCheckRow, type BiomarkerCorrection } from "@/components/BiomarkerCheckRow";
import { ConsiliumView, type CurrentConsult } from "@/components/ConsiliumView";
import { EmergencyScreen, RedFlagInfo } from "@/components/EmergencyScreen";
import { LoginSheet } from "@/components/LoginSheet";
import {
  DOCUMENT_DESKTOP_ACCEPT,
  DOCUMENT_NOTE,
  DOCUMENT_OPTIONS,
  isImage,
  prepareDocumentPhoto,
  useFilePicker,
} from "@/components/AttachmentPicker";
import { AccountCard } from "@/components/AccountCard";
import { AppUpdate } from "@/components/AppUpdate";
import { InstallCard } from "@/components/InstallCard";
import AnswerStatusToggle from "@/components/AnswerStatusToggle";
import { DoctorTab } from "@/components/DoctorTab";
import { SHEET_NAME_KEY } from "@/components/DoctorSheet";
import { Me, authPost, clearSession, ensureSession, loginNotice } from "@/lib/auth";
import {
  AlertTriangleIcon,
  CheckCircleIcon,
  FileMedicalIcon,
  PlusIcon,
  HeartPulseIcon,
  PhoneIcon,
  ShieldCheckIcon,
  StethoscopeIcon,
  TrashIcon,
  UploadCloudIcon,
  UserIcon,
} from "@/components/Icons";

type TabKey = "help" | "records" | "doctor" | "profile";

function toInputStatus(s: AnswerStatus | undefined): AnswerStatusInput {
  return s === "none" || s === "dont_know" ? s : "unknown";
}

// Совпадает с MAX_PHOTO_PAGES в backend/app/api/routes.py
const MAX_PHOTO_PAGES = 6;

function ingestResultText(doc: MedicalDoc): string {
  const hidden = `Личные данные удалены (${doc.pii_redacted_count})`;
  if (isConclusionDoc(doc)) {
    return `Распознали как «${docKindLabel(doc)}», сохранили заключение врача. ${hidden}.`;
  }
  return `${hidden}, распознано показателей: ${doc.biomarkers.length}.`;
}

// Значения совпадают с backend/app/services/profile_fields.py (BLOOD_TYPES).
const BLOOD_TYPES = [
  "O(I) Rh+",
  "O(I) Rh-",
  "A(II) Rh+",
  "A(II) Rh-",
  "B(III) Rh+",
  "B(III) Rh-",
  "AB(IV) Rh+",
  "AB(IV) Rh-",
];

export default function HomePage() {
  const [accountId, setAccountId] = useState<string>("");
  // Чей аккаунт на экране прямо сейчас: ответ, пришедший после входа или выхода, показывать нельзя
  const accountRef = useRef("");
  const [me, setMe] = useState<Me | null>(null);
  const [loginMode, setLoginMode] = useState<"login" | "link" | null>(null);
  const [activeTab, setActiveTab] = useState<TabKey>("help");
  const [emergency, setEmergency] = useState<RedFlagInfo | null>(null);
  const [emergencyOpen, setEmergencyOpen] = useState(false);
  const [toast, setToast] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  // Profile state (structured UX)
  const [birthYear, setBirthYear] = useState<string>("");
  const [sex, setSex] = useState<"female" | "male" | "">("");
  const [bloodType, setBloodType] = useState<string>("");
  const [heightCm, setHeightCm] = useState<string>("");
  const [weightKg, setWeightKg] = useState<string>("");
  const [chronicList, setChronicList] = useState<string[]>([]);
  const [newChronic, setNewChronic] = useState("");
  const [allergyList, setAllergyList] = useState<string[]>([]);
  const [newAllergy, setNewAllergy] = useState("");
  const [medications, setMedications] = useState<MedicationItem[]>([{ name: "", dosage: "", schedule: "" }]);
  const [profile, setProfile] = useState<ProfileData | null>(null);
  // Разбор, открытый на вкладке «Мне плохо»: к нему можно вернуться из «Для врача»
  const [currentConsult, setCurrentConsult] = useState<CurrentConsult | null>(null);
  // «Нет» / «Не знаю» для пустых полей: без ответа поле считается «не заполнено»
  const [allergyStatus, setAllergyStatus] = useState<AnswerStatusInput>("unknown");
  const [chronicStatus, setChronicStatus] = useState<AnswerStatusInput>("unknown");
  const [medsStatus, setMedsStatus] = useState<AnswerStatusInput>("unknown");
  // Пока анкета не загружена с сервера, сохранять нельзя: пустая форма затёрла бы данные
  const [profileState, setProfileState] = useState<"loading" | "ready" | "error">("loading");

  // Documents & Trends state
  const [documents, setDocuments] = useState<MedicalDoc[]>([]);
  const [trends, setTrends] = useState<TrendSeries[]>([]);
  const [bioFilter, setBioFilter] = useState<"all" | "abnormal">("all");
  const [rawPasteText, setRawPasteText] = useState<string>("");
  const [showPasteBox, setShowPasteBox] = useState<boolean>(false);
  const [dragActive, setDragActive] = useState<boolean>(false);
  const [uploading, setUploading] = useState<boolean>(false);
  // Фото, про которые ждём ответа: один документ или разные
  const [pendingPhotos, setPendingPhotos] = useState<File[]>([]);

  function showToast(type: "ok" | "err", text: string) {
    setToast({ type, text });
  }

  function resetLocalState() {
    setDocuments([]);
    setTrends([]);
    setProfile(null);
    setBirthYear("");
    setSex("");
    setBloodType("");
    setHeightCm("");
    setWeightKg("");
    setChronicList([]);
    setAllergyList([]);
    setMedications([{ name: "", dosage: "", schedule: "" }]);
    setAllergyStatus("unknown");
    setChronicStatus("unknown");
    setMedsStatus("unknown");
    setProfileState("loading");
    // Введённое, но не сохранённое: чужое не должно уйти в другой аккаунт следующим сохранением
    setNewChronic("");
    setNewAllergy("");
    setRawPasteText("");
    setShowPasteBox(false);
    setPendingPhotos([]);
  }

  async function applySession(next: Me) {
    const switched = next.account_id !== accountRef.current;
    accountRef.current = next.account_id;
    setMe(next);
    setAccountId(next.account_id);
    if (switched) resetLocalState();
    await refreshAll(next.account_id);
  }

  async function initSession() {
    try {
      const current = await ensureSession();
      await applySession(current);
    } catch {
      // Backend might be starting up
    }
  }

  useEffect(() => {
    void initSession();
    // Возврат с листа для врача (/doctor/preview) ведёт на /?tab=doctor
    const tab = new URLSearchParams(window.location.search).get("tab");
    if (tab === "doctor" || tab === "records" || tab === "profile") {
      setActiveTab(tab);
      window.history.replaceState(null, "", window.location.pathname);
    }
    const notice = window.sessionStorage.getItem("chtosomnoy_login_notice");
    if (notice) {
      window.sessionStorage.removeItem("chtosomnoy_login_notice");
      showToast("ok", notice);
    }
    const onChanged = () => void initSession();
    window.addEventListener("chtosomnoy:session-changed", onChanged);
    return () => window.removeEventListener("chtosomnoy:session-changed", onChanged);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleLoggedIn(next: Me) {
    const wasLink = loginMode === "link";
    setLoginMode(null);
    await applySession(next);
    showToast(
      "ok",
      wasLink
        ? "Способ входа добавлен."
        : loginNotice(next)
    );
  }

  async function handleLogout(everywhere: boolean) {
    if (
      !window.confirm(
        everywhere
          ? "Выйти на всех устройствах? Данные останутся в аккаунте, войти можно будет снова."
          : "Выйти? Данные останутся в аккаунте, на этом устройстве их не будет видно до следующего входа."
      )
    )
      return;
    try {
      await authPost(everywhere ? "/auth/logout-all" : "/auth/logout");
    } catch {
      // сессия уже недействительна — всё равно выходим локально
    }
    clearSession();
    resetLocalState();
    // ФИО для листа врача хранится только в браузере: при выходе и удалении его тоже стираем
    window.localStorage.removeItem(SHEET_NAME_KEY);
    await initSession();
    showToast("ok", "Вы вышли из аккаунта.");
  }

  async function handleExport() {
    try {
      const data = await apiFetch<unknown>(`/account/${accountId}/export`);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `moi-dannye-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      showToast("err", "Не получилось выгрузить данные. Попробуйте ещё раз.");
    }
  }

  async function loadProfile(accId: string) {
    if (accountRef.current !== accId) return;
    setProfileState("loading");
    try {
      const prof = await apiFetch<ProfileData>(`/profile/${accId}`);
      if (accountRef.current !== accId) return;
      setProfile(prof);
      setBirthYear(prof.birth_year ? String(prof.birth_year) : "");
      // Вариант «Другой» убран: старое значение показываем как «Не указан».
      setSex(prof.sex === "female" || prof.sex === "male" ? prof.sex : "");
      setBloodType(prof.blood_type || "");
      setHeightCm(prof.height_cm ? String(prof.height_cm) : "");
      setWeightKg(prof.weight_kg ? String(prof.weight_kg) : "");
      setChronicList(prof.chronic_conditions || []);
      setAllergyList(prof.allergies || []);
      setMedications(
        prof.current_medications?.length ? prof.current_medications : [{ name: "", dosage: "", schedule: "" }]
      );
      setAllergyStatus(toInputStatus(prof.allergies_status));
      setChronicStatus(toInputStatus(prof.chronic_status));
      setMedsStatus(toInputStatus(prof.medications_status));
      setProfileState("ready");
    } catch {
      if (accountRef.current === accId) setProfileState("error");
    }
  }

  async function refreshAll(accId: string) {
    if (accountRef.current !== accId) return;
    // Анкета грузится отдельно: сбой анализов не должен оставлять форму пустой и доступной для сохранения
    void loadProfile(accId);
    try {
      const docs = await apiFetch<MedicalDoc[]>(`/documents/${accId}`);
      if (accountRef.current !== accId) return;
      setDocuments(docs);
      const tr = await apiFetch<{ series: TrendSeries[] }>(
        `/biomarkers/${accId}/trends`
      );
      if (accountRef.current !== accId) return;
      setTrends(tr.series);
    } catch {
      // Backend might be starting up
    }
  }

  /** Загружает один документ: файл или несколько фото его страниц. Возвращает текст для уведомления. */
  async function uploadDocument(files: File[]): Promise<{ ok: boolean; text: string }> {
    try {
      const fd = new FormData();
      fd.append("account_id", accountId);
      fd.append("doc_type", "auto");
      for (const [i, file] of files.entries()) {
        const { blob, name } = isImage(file) ? await prepareDocumentPhoto(file) : { blob: file, name: file.name };
        fd.append(i === 0 ? "file" : "more_pages", blob, name);
      }
      const doc = await apiFetch<MedicalDoc>("/documents/upload", {
        method: "POST",
        body: fd,
      });
      return { ok: true, text: `Документ добавлен. ${ingestResultText(doc)}` };
    } catch (err: any) {
      return {
        ok: false,
        text: apiErrorMessage(err, "Не получилось загрузить файл. Проверьте, что это PDF, фото или текст, и попробуйте ещё раз."),
      };
    }
  }

  /** Загружает документы по очереди. Ошибка одного файла не должна затеряться за успехом следующего. */
  async function uploadDocuments(groups: File[][]) {
    if (!accountId || !groups.length) return;
    setUploading(true);
    setToast(null);
    const failed: string[] = [];
    let lastOk = "";
    try {
      for (const files of groups) {
        const res = await uploadDocument(files);
        if (res.ok) lastOk = res.text;
        else failed.push(groups.length > 1 ? `«${files[0].name}»: ${res.text}` : res.text);
      }
      if (failed.length) {
        const added = groups.length - failed.length;
        showToast("err", `${added ? `Добавлено документов: ${added}. ` : ""}${failed.join(" ")}`);
      } else {
        showToast("ok", groups.length > 1 ? `Добавлено документов: ${groups.length}.` : lastOk);
      }
      await refreshAll(accountId);
    } finally {
      setUploading(false);
    }
  }

  // Несколько фото сразу: это могут быть страницы одного бланка, поэтому спрашиваем.
  // Остальные файлы (PDF, текст) загружаем по одному, каждый как свой документ.
  async function processFiles(list: FileList | File[] | null) {
    const files = Array.from(list || []);
    if (!files.length || uploading) return;
    const photos = files.filter(isImage);
    if (photos.length < 2) {
      setPendingPhotos([]);
      return uploadDocuments(files.map((f) => [f]));
    }
    setPendingPhotos(photos);
    await uploadDocuments(files.filter((f) => !isImage(f)).map((f) => [f]));
  }

  function submitPhotos(asOne: boolean) {
    const photos = pendingPhotos;
    setPendingPhotos([]);
    void uploadDocuments(asOne ? [photos] : photos.map((f) => [f]));
  }

  // Тот же выбор файлов, что у «+» под жалобой: на телефоне меню с камерой, на компьютере диалог
  const docPicker = useFilePicker({
    options: DOCUMENT_OPTIONS,
    desktopAccept: DOCUMENT_DESKTOP_ACCEPT,
    onFiles: (files) => void processFiles(files),
    note: DOCUMENT_NOTE,
    title: "Как добавить документ",
  });

  function handleDrop(e: React.DragEvent) {
    e.preventDefault();
    setDragActive(false);
    void processFiles(e.dataTransfer.files);
  }

  // Скриншот из буфера обмена (Ctrl+V) на вкладке «Анализы», как в поле жалобы
  useEffect(() => {
    if (activeTab !== "records") return;
    const onPaste = (e: ClipboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === "TEXTAREA" || target.tagName === "INPUT")) return;
      const files = Array.from(e.clipboardData?.files || []);
      if (!files.length) return;
      e.preventDefault();
      void processFiles(files);
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  });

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
          doc_type: "auto",
          raw_text: textToLoad,
        }),
      });
      setRawPasteText("");
      setShowPasteBox(false);
      showToast("ok", `Готово. ${ingestResultText(doc)}`);
      await refreshAll(accountId);
    } catch (err: any) {
      showToast("err", "Не получилось распознать текст. Попробуйте вставить его ещё раз.");
    } finally {
      setUploading(false);
    }
  }

  async function handleDeleteDocument(doc: MedicalDoc) {
    const what = doc.biomarkers.length
      ? `Удалить «${doc.title}» и ${doc.biomarkers.length} показателей из него? Это нельзя отменить.`
      : `Удалить «${doc.title}»? Это нельзя отменить.`;
    if (!window.confirm(what)) return;
    try {
      await apiFetch(`/documents/${doc.id}`, { method: "DELETE" });
      showToast("ok", "Документ удалён.");
      await refreshAll(accountId);
    } catch (err) {
      showToast("err", apiErrorMessage(err, "Не получилось удалить документ. Попробуйте ещё раз."));
    }
  }

  async function handleCheckBiomarker(docId: string, biomarkerId: string, fix: BiomarkerCorrection): Promise<boolean> {
    try {
      await apiFetch(`/documents/${docId}/confirm`, {
        method: "POST",
        body: JSON.stringify({
          items: [{ biomarker_id: biomarkerId, confirmed: true, ...fix }],
        }),
      });
      showToast(
        "ok",
        fix.remove ? "Показатель убран." : Object.keys(fix).length ? "Показатель исправлен." : "Показатель подтверждён."
      );
      await refreshAll(accountId);
      return true;
    } catch (err: any) {
      showToast("err", apiErrorMessage(err, "Не получилось сохранить. Попробуйте ещё раз."));
      return false;
    }
  }

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    setToast(null);
    if (profileState !== "ready") return;
    // Введённое, но не добавленное кнопкой «+ Добавить» тоже сохраняем, а не теряем
    const chronicToSave = newChronic.trim() ? [...chronicList, newChronic.trim()] : chronicList;
    const allergiesToSave = newAllergy.trim() ? [...allergyList, newAllergy.trim()] : allergyList;
    const medsToSave = medications.filter((m) => m.name.trim());
    try {
      const saved = await apiFetch<ProfileData>("/profile", {
        method: "POST",
        body: JSON.stringify({
          account_id: accountId,
          birth_year: birthYear ? Number(birthYear) : null,
          sex: sex || null,
          blood_type: bloodType || null,
          height_cm: heightCm ? Number(heightCm) : null,
          weight_kg: weightKg ? Number(weightKg) : null,
          chronic_conditions: chronicToSave,
          allergies: allergiesToSave,
          // surgeries и family_history форма не редактирует, поэтому не отправляет: сервер их сохранит
          current_medications: medsToSave,
          chronic_status: chronicToSave.length ? "unknown" : chronicStatus,
          allergies_status: allergiesToSave.length ? "unknown" : allergyStatus,
          medications_status: medsToSave.length ? "unknown" : medsStatus,
        }),
      });
      setProfile(saved);
      setChronicList(saved.chronic_conditions || []);
      setAllergyList(saved.allergies || []);
      setNewChronic("");
      setNewAllergy("");
      setAllergyStatus(toInputStatus(saved.allergies_status));
      setChronicStatus(toInputStatus(saved.chronic_status));
      setMedsStatus(toInputStatus(saved.medications_status));
      showToast("ok", "Профиль сохранён.");
    } catch (err: any) {
      showToast("err", "Не получилось сохранить профиль. Попробуйте ещё раз.");
    }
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
      showToast("err", "Не получилось удалить данные. Попробуйте ещё раз.");
      return;
    }
    clearSession();
    resetLocalState();
    // ФИО для листа врача хранится только в браузере: при выходе и удалении его тоже стираем
    window.localStorage.removeItem(SHEET_NAME_KEY);
    await initSession();
    showToast("ok", me?.is_anonymous ? "Все ваши данные удалены." : "Аккаунт и все его данные удалены.");
  }

  // «Норма не указана» — не отклонение: в фильтр попадают только значения вне нормы
  const isAbnormalSeries = (t: TrendSeries) =>
    ["low", "high", "critical", "abnormal"].includes(t.points[t.points.length - 1]?.status ?? "");
  const abnormalCount = trends.filter(isAbnormalSeries).length;
  const visibleTrends = bioFilter === "abnormal" ? trends.filter(isAbnormalSeries) : trends;

  function openEmergency(rf: RedFlagInfo | null) {
    setEmergency(rf);
    setEmergencyOpen(true);
  }

  function goToTab(key: TabKey) {
    setActiveTab(key);
    setToast(null);
    if (typeof window !== "undefined") window.scrollTo({ top: 0 });
  }

  const navItems: {
    key: TabKey;
    label: string;
    Icon: React.FC<{ className?: string }>;
  }[] = [
    { key: "help", label: "Мне плохо", Icon: HeartPulseIcon },
    { key: "records", label: "Анализы", Icon: FileMedicalIcon },
    { key: "doctor", label: "Для врача", Icon: StethoscopeIcon },
    { key: "profile", label: "Профиль", Icon: UserIcon },
  ];

  return (
    <div className="min-h-screen pb-[calc(5.5rem+env(safe-area-inset-bottom))] md:pb-12">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:bg-white focus:px-4 focus:py-2 focus:rounded-xl"
      >
        Перейти к содержимому
      </a>
      <header className="sticky top-0 z-40 bg-white/95 backdrop-blur border-b border-slate-200 pt-[env(safe-area-inset-top)]">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-2 sm:gap-4">
          <button
            type="button"
            onClick={() => goToTab("help")}
            className="flex items-center gap-2.5 min-h-[44px]"
            aria-label={`${APP_NAME}, на главную`}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/web-doctor-mark.svg" alt="" aria-hidden="true" width={40} height={40} className="w-10 h-10 shrink-0" />
            <span className="text-lg font-bold text-slate-900 whitespace-nowrap">{APP_NAME}</span>
          </button>

          <nav aria-label="Разделы" className="hidden md:flex items-center gap-1">
            {navItems.map(({ key, label }) => (
              <button
                key={key}
                type="button"
                onClick={() => goToTab(key)}
                aria-current={activeTab === key ? "page" : undefined}
                className={`min-h-[44px] px-4 rounded-xl text-base font-semibold transition ${
                  activeTab === key ? "bg-teal-50 text-teal-800" : "text-slate-700 hover:bg-slate-100"
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          <div className="flex items-center gap-2">
          {me?.is_anonymous ? (
            <button
              type="button"
              onClick={() => setLoginMode("login")}
              aria-label="Войти"
              className="min-w-[44px] min-h-[44px] sm:px-3.5 rounded-full border border-slate-300 text-slate-800 text-base font-semibold hover:bg-slate-100 inline-flex items-center justify-center gap-1.5 whitespace-nowrap"
            >
              <UserIcon className="w-5 h-5 sm:hidden" />
              <span className="hidden sm:inline">Войти</span>
            </button>
          ) : me ? (
            <button
              type="button"
              onClick={() => goToTab("profile")}
              aria-label="Вы вошли. Открыть профиль"
              className="hidden sm:inline-flex min-w-[44px] min-h-[44px] items-center justify-center rounded-full bg-teal-50 text-teal-800 hover:bg-teal-100"
            >
              <UserIcon className="w-5 h-5" />
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => openEmergency(null)}
            aria-label="Экстренная помощь: позвонить 103"
            className="min-h-[44px] px-3 sm:px-4 rounded-full bg-red-100 text-red-700 inline-flex whitespace-nowrap items-center gap-2 text-base font-bold hover:bg-red-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-red-600"
          >
            <PhoneIcon className="w-5 h-5" />
            SOS 103
          </button>
          </div>
        </div>
      </header>

      <main id="main" className="max-w-6xl mx-auto px-4 sm:px-6 pt-5 sm:pt-8 space-y-6">
        <AppUpdate />
        {toast && (
          <div
            role={toast.type === "err" ? "alert" : "status"}
            className={`flex items-center justify-between gap-3 p-4 rounded-2xl border text-base ${
              toast.type === "ok"
                ? "bg-emerald-50 border-emerald-200 text-emerald-950"
                : "bg-rose-50 border-rose-200 text-rose-950"
            }`}
          >
            <div className="flex items-center gap-2.5">
              {toast.type === "ok" ? (
                <CheckCircleIcon className="w-5 h-5 shrink-0 text-emerald-700" />
              ) : (
                <AlertTriangleIcon className="w-5 h-5 shrink-0 text-rose-700" />
              )}
              <span>{toast.text}</span>
            </div>
            <button
              type="button"
              onClick={() => setToast(null)}
              aria-label="Закрыть уведомление"
              className="w-11 h-11 shrink-0 rounded-xl text-lg opacity-70 hover:opacity-100"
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
                      {documents.length === 0
                        ? "Здесь пока пусто"
                        : "Добавьте анализы и обследования"}
                    </h2>
                    <p className="text-sm text-slate-600 mt-1 max-w-xl">
                      {documents.length === 0
                        ? "Загрузите первый документ, и мы соберём из него ваши показатели или заключение врача."
                        : "Новые результаты добавятся к уже загруженным, а показатели выстроятся по датам."}
                    </p>
                    <ul className="mt-3 flex flex-wrap gap-2 text-xs font-medium text-slate-700">
                      <li className="px-2.5 py-1 rounded-full bg-slate-100">Анализы из лаборатории</li>
                      <li className="px-2.5 py-1 rounded-full bg-slate-100">УЗИ, МРТ, КТ</li>
                      <li className="px-2.5 py-1 rounded-full bg-slate-100">Выписки и заключения врачей</li>
                    </ul>
                    <p className="mt-3 inline-flex items-center gap-1.5 text-xs text-emerald-800">
                      <ShieldCheckIcon className="w-3.5 h-3.5 shrink-0" />
                      ФИО, телефон и адрес удаляем ещё до сохранения
                    </p>
                  </div>
                </div>
              </div>

              <div className="mt-5 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={docPicker.open}
                  disabled={uploading}
                  aria-haspopup={docPicker.isTouch ? "dialog" : undefined}
                  className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 shadow-sm transition disabled:opacity-60"
                >
                  <PlusIcon className="w-4 h-4" />
                  <span>{uploading ? "Распознаём…" : "Добавить документ"}</span>
                </button>
                {docPicker.element}

                <button
                  type="button"
                  onClick={() => setShowPasteBox((v) => !v)}
                  className="px-4 py-2.5 rounded-xl bg-slate-100 text-slate-700 text-sm font-medium hover:bg-slate-200 transition"
                >
                  {showPasteBox ? "Скрыть ввод текста" : "Вставить текст вручную"}
                </button>
              </div>
              <p className="mt-2.5 text-sm text-slate-500">
                {docPicker.isTouch
                  ? "Сфотографируйте документ, выберите из галереи одно или несколько фото или PDF"
                  : "Фото (можно несколько сразу) или PDF: перетащите сюда или вставьте скриншот"}
              </p>

              {pendingPhotos.length > 1 && (
                <div role="group" aria-label="Как добавить фото" className="mt-4 rounded-2xl bg-teal-50 border border-teal-200 p-4">
                  <p className="text-base font-semibold text-slate-900">
                    Выбрано фото: {pendingPhotos.length}. Это страницы одного документа?
                  </p>
                  <p className="mt-1 text-sm text-slate-600">
                    {pendingPhotos.length > MAX_PHOTO_PAGES
                      ? `В один документ можно объединить не больше ${MAX_PHOTO_PAGES} фото.`
                      : "Например, один бланк на двух листах с одной датой."}
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    <button
                      type="button"
                      disabled={uploading || pendingPhotos.length > MAX_PHOTO_PAGES}
                      onClick={() => submitPhotos(true)}
                      className="min-h-[44px] px-4 py-2 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 disabled:opacity-40"
                    >
                      Да, один документ
                    </button>
                    <button
                      type="button"
                      disabled={uploading}
                      onClick={() => submitPhotos(false)}
                      className="min-h-[44px] px-4 py-2 rounded-xl bg-white border border-slate-300 text-slate-800 text-sm font-semibold hover:bg-slate-50 disabled:opacity-40"
                    >
                      Нет, разные документы
                    </button>
                    <button
                      type="button"
                      onClick={() => setPendingPhotos([])}
                      className="min-h-[44px] px-3 py-2 text-sm font-medium text-slate-600 hover:text-slate-900"
                    >
                      Отмена
                    </button>
                  </div>
                </div>
              )}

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
                    Добавить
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
                      Ваши показатели
                    </h3>
                    <p className="text-xs text-slate-500">
                      Результаты разных лабораторий приведены к одним единицам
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
            {documents.length > 0 && (
            <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm">
              <div className="flex items-center justify-between mb-4">
                <h3 className="text-base font-bold text-slate-900">
                  Загруженные документы ({documents.length})
                </h3>
                {documents.length > 0 && (
                  <button
                    type="button"
                    onClick={() => goToTab("help")}
                    className="text-xs font-semibold text-teal-700 hover:text-teal-900"
                  >
                    Разобрать самочувствие с учётом анализов →
                  </button>
                )}
              </div>

              {(
                <div className="space-y-3.5">
                  {documents.map((doc) => (
                    <div
                      key={doc.id}
                      className="rounded-2xl border border-slate-200 p-4 bg-slate-50/40 hover:bg-white transition"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`text-xs px-2.5 py-0.5 rounded-full font-semibold border ${
                              isConclusionDoc(doc)
                                ? "bg-sky-50 text-sky-800 border-sky-200"
                                : "bg-teal-50 text-teal-800 border-teal-200"
                            }`}
                          >
                            {docKindLabel(doc)}
                          </span>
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
                        <div className="flex items-center gap-2">
                          <span className="inline-flex items-center gap-1 text-xs bg-emerald-50 text-emerald-800 border border-emerald-200 px-2.5 py-0.5 rounded-full font-semibold">
                            <ShieldCheckIcon className="w-3.5 h-3.5" />
                            Личные данные скрыты
                          </span>
                          <button
                            type="button"
                            onClick={() => handleDeleteDocument(doc)}
                            aria-label={`Удалить документ ${doc.title}`}
                            title="Удалить документ"
                            className="inline-flex items-center gap-1 text-xs px-2.5 py-1 rounded-lg text-slate-500 hover:text-rose-700 hover:bg-rose-50 transition"
                          >
                            <TrashIcon className="w-3.5 h-3.5" />
                            Удалить
                          </button>
                        </div>
                      </div>

                      {isConclusionDoc(doc) && doc.clinical_summary && (
                        <div className="mt-3 p-3.5 rounded-xl bg-white border border-slate-200 text-sm text-slate-800 whitespace-pre-line leading-relaxed">
                          {doc.clinical_summary}
                        </div>
                      )}

                      {doc.biomarkers.some((b) => b.needs_confirmation) && (
                        <div className="mt-3 p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-950 space-y-2">
                          <div className="font-bold">
                            Сверьте с бланком. Если что-то распознано неверно, нажмите «Исправить».
                          </div>
                          {doc.biomarkers
                            .filter((b) => b.needs_confirmation)
                            .map((b) => (
                              <BiomarkerCheckRow
                                key={b.id}
                                item={b}
                                onSubmit={(fix) => handleCheckBiomarker(doc.id, b.id, fix)}
                              />
                            ))}
                        </div>
                      )}

                      <details className="mt-3 text-xs text-slate-600">
                        <summary className="cursor-pointer font-semibold text-teal-800 select-none">
                          Посмотреть, что сохранилось (ваших ФИО здесь нет)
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
            )}
          </div>
        )}

        {/* TAB 2: STRUCTURED PROFILE & MEDICATION BUILDER */}
        {activeTab === "profile" && (
          <div className="space-y-6">
          <AccountCard
            me={me}
            onLogin={() => setLoginMode("login")}
            onLink={() => setLoginMode("link")}
            onLogout={handleLogout}
            onChanged={(next) => setMe(next)}
          />
          <InstallCard place="profile" isAnonymous={me?.is_anonymous ?? true} onLogin={() => setLoginMode("login")} />
          <form
            onSubmit={handleSaveProfile}
            className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-6"
          >
            <div>
              <h2 className="text-lg font-bold text-slate-900">
                Профиль здоровья
              </h2>
              <p className="text-sm text-slate-600 mt-1">
                Без ФИО и паспорта. Эти данные помогают проверить опасные сочетания лекарств, а врач увидит их на одном листе.
              </p>
            </div>

            {profileState === "loading" && (
              <p role="status" className="text-sm text-slate-600">Загружаем ваш профиль…</p>
            )}
            {profileState === "error" && (
              <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900 flex flex-wrap items-center gap-3">
                <span>Не получилось загрузить профиль. Чтобы не затереть сохранённые данные, правка пока недоступна.</span>
                <button
                  type="button"
                  onClick={() => accountId && void loadProfile(accountId)}
                  className="px-3 py-1.5 rounded-lg bg-white border border-rose-300 font-semibold hover:bg-rose-100"
                >
                  Повторить
                </button>
              </div>
            )}

            <fieldset disabled={profileState !== "ready"} className="space-y-6 min-w-0 disabled:opacity-60">
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-3.5">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Год рождения
                </label>
                <input
                  type="number"
                  value={birthYear}
                  placeholder="Например, 1988"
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
                  <option value="">Не указан</option>
                  <option value="female">Женский</option>
                  <option value="male">Мужской</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Группа крови
                </label>
                <select
                  value={bloodType}
                  onChange={(e) => setBloodType(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm bg-white"
                >
                  <option value="">Не знаю</option>
                  {BLOOD_TYPES.map((bt) => (
                    <option key={bt} value={bt}>
                      {bt.replace("Rh-", "Rh−")}
                    </option>
                  ))}
                  {bloodType && !BLOOD_TYPES.includes(bloodType) && (
                    <option value={bloodType}>{bloodType} (как было записано)</option>
                  )}
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Рост (см)
                </label>
                <input
                  type="number"
                  value={heightCm}
                  placeholder="170"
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
                  placeholder="65"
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
                  className="flex-1 min-w-0 rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (newChronic.trim()) {
                      setChronicList((prev) => [...prev, newChronic.trim()]);
                      setNewChronic("");
                      setChronicStatus("unknown");
                    }
                  }}
                  className="shrink-0 whitespace-nowrap px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold"
                >
                  + Добавить
                </button>
              </div>
              {chronicList.length === 0 && !newChronic.trim() && (
                <AnswerStatusToggle value={chronicStatus} onChange={setChronicStatus} noneLabel="Нет хронических" />
              )}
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
                  className="flex-1 min-w-0 rounded-xl border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={() => {
                    if (newAllergy.trim()) {
                      setAllergyList((prev) => [...prev, newAllergy.trim()]);
                      setNewAllergy("");
                      setAllergyStatus("unknown");
                    }
                  }}
                  className="shrink-0 whitespace-nowrap px-4 py-2 rounded-xl bg-rose-50 hover:bg-rose-100 text-rose-900 border border-rose-200 text-xs font-semibold"
                >
                  + Добавить
                </button>
              </div>
              {allergyList.length === 0 && !newAllergy.trim() && (
                <AnswerStatusToggle value={allergyStatus} onChange={setAllergyStatus} noneLabel="Аллергий нет" />
              )}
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
              {!medications.some((m) => m.name.trim()) && (
                <AnswerStatusToggle value={medsStatus} onChange={setMedsStatus} noneLabel="Ничего не принимаю" />
              )}
            </div>

            <button
              type="submit"
              className="w-full sm:w-auto px-6 py-3 rounded-xl bg-teal-700 text-white text-sm font-semibold hover:bg-teal-800 shadow-sm transition"
            >
              Сохранить профиль здоровья
            </button>
            </fieldset>
          </form>

          {/* Privacy Control Card */}
          <section className="bg-white border border-slate-200/90 rounded-3xl p-5 sm:p-7 shadow-sm space-y-4">
            <div className="flex items-center gap-2.5">
              <ShieldCheckIcon className="w-5 h-5 text-teal-700" />
              <h3 className="text-base font-bold text-slate-900">
                Ваши данные
              </h3>
            </div>
            <p className="text-xs text-slate-600">
              {me && !me.is_anonymous
                ? "Вы вошли: данные доступны на любом устройстве после входа."
                : "Вы не вошли: данные привязаны к этому браузеру. Войдите (карточка вверху), чтобы их не потерять."}
            </p>
            <div className="flex flex-wrap gap-3">
              <button
                type="button"
                onClick={handleExport}
                className="px-4 py-2.5 rounded-xl bg-slate-100 border border-slate-200 text-slate-800 text-xs font-semibold hover:bg-slate-200"
              >
                Скачать все мои данные
              </button>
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

        {/* МНЕ ПЛОХО: главный сценарий. Не размонтируем при уходе на другие вкладки,
            иначе пропадают введённый текст, ответы и результат. */}
        <div hidden={activeTab !== "help"}>
          <ConsiliumView
            accountId={accountId}
            hasDocuments={documents.length > 0}
            onGoToDoctorView={() => goToTab("doctor")}
            onGoToRecords={() => goToTab("records")}
            onRedFlag={(rf) => openEmergency(rf)}
            onSos={() => openEmergency(null)}
            onCurrentResultChange={setCurrentConsult}
            installCard={
              <InstallCard place="home" isAnonymous={me?.is_anonymous ?? true} onLogin={() => setLoginMode("login")} />
            }
          />
        </div>

        {/* TAB 4: лист для врача (вся логика в DoctorTab) */}
        {activeTab === "doctor" && (
          <DoctorTab
            key={accountId}
            onToast={showToast}
            onGoToProfile={() => goToTab("profile")}
            onGoToRecords={() => goToTab("records")}
            currentConsult={currentConsult}
            onBackToConsult={() => goToTab("help")}
          />
        )}
      </main>


      {/* Нижнее меню для телефона и Telegram Mini App */}
      <nav
        aria-label="Разделы"
        className="md:hidden fixed bottom-0 left-0 right-0 z-40 bg-white/95 backdrop-blur border-t border-slate-200 px-2 pt-1.5 pb-[max(0.5rem,env(safe-area-inset-bottom))]"
      >
        <div className="grid grid-cols-4 gap-1 max-w-md mx-auto">
          {navItems.map(({ key, label, Icon }) => {
            const active = activeTab === key;
            return (
              <button
                key={key}
                type="button"
                onClick={() => goToTab(key)}
                aria-current={active ? "page" : undefined}
                className={`min-h-[56px] flex flex-col items-center justify-center gap-0.5 rounded-xl transition ${
                  active ? "text-teal-800 bg-teal-50" : "text-slate-600"
                }`}
              >
                <Icon className="w-6 h-6" />
                <span className="text-xs font-semibold">{label}</span>
              </button>
            );
          })}
        </div>
      </nav>

      <LoginSheet
        open={loginMode !== null}
        mode={loginMode ?? "login"}
        onClose={() => setLoginMode(null)}
        onDone={handleLoggedIn}
      />

      {emergencyOpen && (
        <EmergencyScreen
          redFlag={emergency}
          onClose={() => setEmergencyOpen(false)}
          onShowDoctorSheet={() => {
            setEmergencyOpen(false);
            goToTab("doctor");
          }}
        />
      )}
    </div>
  );
}
