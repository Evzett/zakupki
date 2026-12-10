import { useState } from "react";

import { ChevronDown, ChevronRight } from "lucide-react";

import { useSegments } from "@/api/queries";
import type { Decision, FindingCard, WrittenPlace } from "@/api/types";
import { SparkleIcon, XIcon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { kindLabel } from "@/lib/format";
import { cn } from "@/lib/utils";

function Label({ children }: { children: string }) {
  return <p className="text-[12px] leading-5 font-bold text-ink">{children}</p>;
}

/** Строка «что написано» — файл-ссылка, цитата и значение справа (ЧТО НАПИСАНО В ФАЙЛАХ) */
type Source = FindingCard["sources"][number];

/** абзац с выделенной цитатой: где именно в файле это написано */
function Context({ text, quote }: { text: string; quote: string }) {
  const norm = (s: string) => s.toLowerCase().replace(/ё/g, "е");
  const i = quote ? norm(text).indexOf(norm(quote.trim())) : -1;
  if (i < 0) return <>{text}</>;
  const j = i + quote.trim().length;
  return (
    <>
      {text.slice(0, i)}
      <mark className="rounded-[4px] bg-[#fde68a] px-0.5 text-ink">
        {text.slice(i, j)}
      </mark>
      {text.slice(j)}
    </>
  );
}

/** строка «что написано»: клик раскрывает, откуда цитата (файл, раздел, весь абзац) и на что опирается замечание */
function CompareRow({
  w,
  jobId,
  sources,
  onOpen,
}: {
  w: WrittenPlace;
  jobId: string | null;
  sources: Source[];
  onOpen: (w: WrittenPlace) => void;
}) {
  const [open, setOpen] = useState(false);
  const segQ = useSegments(open ? jobId : null, open ? w.file : null);
  const seg = segQ.data?.segments.find((s) => s.segment_id === w.segment_id);
  return (
    <div
      className={cn(
        "flex w-full flex-col gap-2 rounded-[14px] bg-tile p-2.5",
        open && "ring-2 ring-primary ring-inset",
      )}
    >
      <div className="flex w-full items-center gap-2.5">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((v) => !v);
            onOpen(w); // сразу показать место в документе слева
          }}
          className="flex min-w-0 flex-1 flex-col items-start text-left"
        >
          <span className="flex items-center gap-1 text-[11px] leading-[17px] font-semibold text-primary underline decoration-from-font hover:no-underline">
            {open ? (
              <ChevronDown className="size-3.5 shrink-0" aria-hidden />
            ) : (
              <ChevronRight className="size-3.5 shrink-0" aria-hidden />
            )}
            {[w.short, w.where].filter(Boolean).join(", ")}
          </span>
          <span className="text-[12px] leading-[18px] text-ink">
            «{w.quote}»
          </span>
        </button>
        {w.value && (
          <span className="shrink-0 rounded-[12px] bg-[#deddfd] px-2 py-1 text-[14px] leading-[21px] font-bold whitespace-nowrap text-ink">
            {w.value}
          </span>
        )}
      </div>
      {open && (
        <div className="flex flex-col gap-2 rounded-[12px] bg-card p-2.5 text-[12px] leading-[18px]">
          <div className="flex flex-col">
            <span className="text-[11px] font-semibold text-muted-foreground">
              ФАЙЛ
            </span>
            <span className="font-medium break-words text-ink">{w.file}</span>
            {(seg?.where || w.where || seg?.page != null) && (
              <span className="text-muted-foreground">
                {[
                  seg?.section?.trim() || null,
                  seg?.where || w.where || null,
                  seg?.page != null ? `стр. ${seg.page}` : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            )}
          </div>
          <div className="flex flex-col">
            <span className="text-[11px] font-semibold text-muted-foreground">
              ПОЛНЫЙ АБЗАЦ
            </span>
            {segQ.isLoading ? (
              <span className="text-muted-foreground">Загружаю…</span>
            ) : seg ? (
              <p className="whitespace-pre-wrap text-ink">
                <Context text={seg.text} quote={w.quote} />
              </p>
            ) : (
              <p className="text-ink">«{w.quote}»</p>
            )}
          </div>
          {sources.length > 0 && (
            <div className="flex flex-col">
              <span className="text-[11px] font-semibold text-muted-foreground">
                НА ЧТО ОПИРАЕТСЯ ЗАМЕЧАНИЕ
              </span>
              {sources.map((s, i) =>
                s.url ? (
                  <a
                    key={i}
                    href={s.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-primary underline decoration-from-font hover:no-underline"
                  >
                    {s.title}
                  </a>
                ) : (
                  <span key={i} className="text-ink">
                    {s.title}
                  </span>
                ),
              )}
            </div>
          )}
          <Button
            size="pill-sm"
            variant="soft"
            className="self-start"
            onClick={() => onOpen(w)}
          >
            Показать в документе
          </Button>
        </div>
      )}
    </div>
  );
}

function DismissDialog({
  open,
  onOpenChange,
  onConfirm,
  pending,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  onConfirm: (comment: string) => void;
  pending: boolean;
}) {
  const [comment, setComment] = useState("");
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="rounded-3xl sm:max-w-[440px]">
        <DialogHeader>
          <DialogTitle>Это не ошибка</DialogTitle>
          <DialogDescription>
            Замечание уйдёт из счётчиков и не попадёт в результат. Напишите,
            почему, — причина сохранится в истории пакета.
          </DialogDescription>
        </DialogHeader>
        <Textarea
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Например: значения относятся к разным объектам"
          className="min-h-24 rounded-[14px]"
          autoFocus
        />
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="soft" size="pill-sm">
              Отмена
            </Button>
          </DialogClose>
          <Button
            size="pill-sm"
            disabled={pending}
            onClick={() => onConfirm(comment.trim())}
          >
            Это не ошибка
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Пункт списка «Остальные замечания файла» */
export interface FileRemark {
  finding: FindingCard;
  /** пункт в открытом файле: «п. 3.3» */
  where: string;
}

/**
 * Панель замечания справа от документа — вариант А
 * (Figma: «MVP · S2b Замечание — панель справа (версия А)», node 130:178).
 * Документ не двигается; клик по другому абзацу меняет содержимое панели.
 */
export function MvpFindingPanel({
  finding: f,
  index,
  remarks,
  onClose,
  onSelect,
  onOpenPlace,
  onDecide,
  pending,
  jobId = null,
}: {
  finding: FindingCard;
  /** номер замечания среди замечаний открытого файла (с 1) или null, если его там нет */
  index: number | null;
  /** все замечания открытого файла по порядку в тексте */
  remarks: FileRemark[];
  onClose: () => void;
  onSelect: (findingId: string) => void;
  onOpenPlace: (w: WrittenPlace) => void;
  onDecide: (decision: Decision, comment?: string) => Promise<unknown>;
  pending: boolean;
  /** проверка пакета — чтобы показать полный абзац цитаты */
  jobId?: string | null;
}) {
  const [dismissOpen, setDismissOpen] = useState(false);
  const fix = f.how_to_fix;
  const canFix = !!fix?.verified;
  const others = remarks.filter((r) => r.finding.finding_id !== f.finding_id);

  return (
    <aside
      aria-label="Замечание"
      className="flex h-full w-[440px] shrink-0 animate-in flex-col gap-2.5 overflow-y-auto rounded-[24px] bg-card px-[18px] pt-5 pb-4 duration-200 fade-in slide-in-from-right-4"
    >
      <div className="flex items-center gap-2">
        <p className="min-w-0 flex-1 text-[12px] leading-[18px] text-muted-foreground">
          {index != null && remarks.length
            ? `Замечание к файлу · ${index} из ${remarks.length}`
            : "Замечание"}
        </p>
        <button
          type="button"
          onClick={onClose}
          aria-label="Закрыть замечание"
          title="Закрыть (Esc)"
          className="flex size-6 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-ink"
        >
          <XIcon className="size-4" />
        </button>
      </div>

      <span
        className={cn(
          "w-fit rounded-full px-3.5 py-1.5 text-[14px] leading-[18px] font-semibold text-white",
          f.severity === "error" ? "bg-error" : "bg-primary",
        )}
      >
        {kindLabel(f.kind_ru)}
      </span>

      {f.what_written.length > 0 && (
        <div className="flex w-full flex-col gap-1">
          <Label>ЧТО НАПИСАНО В ФАЙЛАХ</Label>
          <div className="flex w-full flex-col gap-1.5">
            {f.what_written.map((w, i) => (
              <CompareRow
                key={`${w.segment_id}-${i}`}
                w={w}
                jobId={jobId}
                sources={f.sources.filter((s) => !s.typical)}
                onOpen={onOpenPlace}
              />
            ))}
          </div>
        </div>
      )}

      {f.sources.length > 0 &&
        (() => {
          const direct = f.sources.filter((s) => !s.typical);
          const typical = f.sources.filter((s) => s.typical);
          return (
            <div className="flex w-full flex-col gap-1">
              <Label>ИСТОЧНИКИ</Label>
              <div className="flex w-full flex-col gap-1.5 rounded-[16px] bg-background p-2.5 text-[12px] leading-[18px]">
                {direct.map((s, i) => (
                  <div key={i} className="flex flex-col">
                    {s.url ? (
                      <a
                        href={s.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-primary underline decoration-from-font hover:no-underline"
                      >
                        {s.title}
                      </a>
                    ) : (
                      <span className="font-medium text-ink">{s.title}</span>
                    )}
                    {s.summary && (
                      <span className="text-muted-foreground">{s.summary}</span>
                    )}
                  </div>
                ))}
                {typical.length > 0 && (
                  <details className="mt-0.5 border-t border-border/60 pt-1.5">
                    <summary className="cursor-pointer select-none text-[11px] font-medium text-muted-foreground hover:text-ink">
                      Типовая практика ФАС ({typical.length})
                    </summary>
                    <div className="mt-1.5 flex flex-col gap-1.5">
                      {typical.map((s, i) => (
                        <div key={i} className="flex flex-col">
                          {s.url ? (
                            <a
                              href={s.url}
                              target="_blank"
                              rel="noreferrer"
                              className="text-primary underline decoration-from-font hover:no-underline"
                            >
                              {s.title}
                            </a>
                          ) : (
                            <span className="text-ink">{s.title}</span>
                          )}
                          {s.summary && (
                            <span className="text-muted-foreground">
                              {s.summary}
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            </div>
          );
        })()}

      {f.calculation && (
        <div className="flex w-full flex-col gap-1">
          <Label>КАК НАШЛИ</Label>
          <p className="text-[12px] leading-[18px] text-muted-foreground">
            {f.calculation}
          </p>
        </div>
      )}

      {fix?.text && (
        <div className="flex w-full flex-col gap-1">
          <Label>КАК ИСПРАВИТЬ</Label>
          <div className="flex min-h-14 flex-col justify-center rounded-[12px] bg-accent-soft px-3 py-2">
            <p className="whitespace-pre-line text-[13px] leading-5 text-ink">
              {fix.text}
            </p>
          </div>
        </div>
      )}

      {f.decision === "open" ? (
        <>
          <div className="flex w-full items-center gap-2">
            <Button
              size="pill-sm"
              disabled={pending}
              onClick={() => onDecide("accepted")}
            >
              <SparkleIcon className="size-4" />
              {canFix ? "Исправить автоматически" : "Подтвердить"}
            </Button>
            <Button
              size="pill-sm"
              className="bg-[#f5f5f5] text-muted-foreground hover:bg-muted"
              disabled={pending}
              onClick={() => setDismissOpen(true)}
            >
              <XIcon className="size-4" />
              Не ошибка
            </Button>
          </div>
          <p className="text-[12px] leading-[18px] text-[#9ea3ad]">
            Двойной клик по тексту — править
          </p>
        </>
      ) : (
        <div className="flex w-full items-center gap-3 rounded-[12px] bg-tile px-3 py-2.5">
          <div className="flex min-w-0 flex-1 flex-col leading-[1.5]">
            <p className="text-[13px] font-semibold text-ink">
              {f.decision === "accepted"
                ? canFix
                  ? "Правка попадёт в результат"
                  : "Замечание подтверждено"
                : "Отмечено: не ошибка"}
            </p>
            {f.decision_comment && (
              <p className="text-[12px] text-muted-foreground">
                {f.decision_comment}
              </p>
            )}
          </div>
          <Button
            size="pill-sm"
            variant="soft"
            disabled={pending}
            onClick={() => onDecide("open")}
          >
            Отменить
          </Button>
        </div>
      )}

      {others.length > 0 && (
        <>
          <hr className="my-1 border-border" />
          <Label>ОСТАЛЬНЫЕ ЗАМЕЧАНИЯ ФАЙЛА</Label>
          <div className="flex w-full flex-col gap-1.5">
            {others.map(({ finding: o, where }) => (
              <button
                key={o.finding_id}
                type="button"
                onClick={() => onSelect(o.finding_id)}
                className="flex w-full items-center gap-3 rounded-[14px] bg-tile px-3 py-2.5 text-left transition-colors hover:bg-muted"
              >
                <span
                  className={cn(
                    "min-w-0 flex-1 text-[14px] leading-5",
                    o.decision === "open"
                      ? "text-ink"
                      : "text-muted-foreground",
                  )}
                >
                  {o.decision === "accepted" && (
                    <span className="text-[#5aa832]">✓ </span>
                  )}
                  {o.title}
                </span>
                {where && (
                  <span className="shrink-0 text-[12px] leading-[18px] text-muted-foreground">
                    {where}
                  </span>
                )}
              </button>
            ))}
          </div>
        </>
      )}

      <DismissDialog
        key={f.finding_id}
        open={dismissOpen}
        onOpenChange={setDismissOpen}
        pending={pending}
        onConfirm={(comment) =>
          onDecide("dismissed", comment).then(() => setDismissOpen(false))
        }
      />
    </aside>
  );
}
