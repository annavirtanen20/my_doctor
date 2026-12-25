"use client";

import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { VoiceInputButton } from "@/components/VoiceInput";

const MIN_ROWS = 3;
const MAX_ROWS = 8;

/**
 * Поле ответа на уточняющий вопрос: 3 строки, растёт вместе с текстом до 8, дальше прокрутка.
 * Enter начинает новую строку. Микрофон дописывает надиктованное к уже введённому тексту.
 */
export function AnswerField({
  id,
  value,
  onChange,
  onAppend,
  onVoiceBusyChange,
  placeholder,
}: {
  id: string;
  value: string;
  onChange: (text: string) => void;
  /** Надиктованный фрагмент: дописать к текущему ответу */
  onAppend: (text: string) => void;
  /** Идёт запись или распознавание: уходить с вопроса рано */
  onVoiceBusyChange: (busy: boolean) => void;
  placeholder?: string;
}) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const [voiceError, setVoiceError] = useState<string | null>(null);

  function fit(scrollToEnd = false) {
    const el = ref.current;
    if (!el) return;
    const css = window.getComputedStyle(el);
    const max = parseFloat(css.lineHeight) * MAX_ROWS + parseFloat(css.paddingTop) + parseFloat(css.paddingBottom);
    const scrollTop = el.scrollTop;
    el.style.height = "auto";
    const full = el.scrollHeight;
    el.style.height = `${Math.min(full, max)}px`;
    el.style.overflowY = full > max ? "auto" : "hidden";
    el.scrollTop = scrollToEnd ? full : scrollTop;
  }

  // Надиктованное дописывается в конец: показываем конец текста, если поле уже с прокруткой
  const appendedRef = useRef(false);
  useLayoutEffect(() => {
    fit(appendedRef.current);
    appendedRef.current = false;
  }, [value]);

  // Поворот телефона меняет ширину, а с ней и число строк
  useEffect(() => {
    const onResize = () => fit();
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  return (
    <div>
      <div className="w-full rounded-2xl border-2 border-slate-300 bg-white transition focus-within:border-teal-600 focus-within:ring-2 focus-within:ring-teal-600/30">
        <textarea
          ref={ref}
          id={id}
          rows={MIN_ROWS}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          enterKeyHint="enter"
          placeholder={placeholder}
          className="block w-full resize-none rounded-2xl bg-transparent px-4 pt-3.5 pb-2 text-lg text-slate-900 placeholder:text-slate-500 focus:outline-none"
        />
        {/* Нажатие на пустое место рядом с микрофоном тоже ставит курсор в поле */}
        <div
          className="flex px-2 pb-2 cursor-text"
          onClick={(e) => {
            if (!(e.target as HTMLElement).closest("button")) ref.current?.focus();
          }}
        >
          <VoiceInputButton
            label="Надиктовать ответ голосом"
            onError={setVoiceError}
            onBusyChange={onVoiceBusyChange}
            onText={(text) => {
              appendedRef.current = true;
              onAppend(text);
            }}
          />
        </div>
      </div>
      {voiceError && (
        <p role="alert" className="mt-2 text-base text-rose-700">
          {voiceError}
        </p>
      )}
    </div>
  );
}
