import type { FindingCard, JobFile } from "@/api/types";
import { FasFileBadge } from "@/components/FasCheck";
import { isFasFile, perFileCounts } from "@/lib/findings";
import { count, ERRORS } from "@/lib/format";
import { cn } from "@/lib/utils";

function subtitle(
  file: JobFile,
  errors: number,
  review: number,
): { text: string; tone: string } {
  if (isFasFile(file))
    return { text: "не проверяется как ТЗ", tone: "text-muted-foreground" };
  if (file.status === "skipped_graphic")
    return { text: "скан — не читается", tone: "text-muted-foreground" };
  if (file.status === "failed")
    return { text: "не прочитан", tone: "text-muted-foreground" };
  if (errors) return { text: count(errors, ERRORS), tone: "text-error" };
  if (review) return { text: `${review} проверить`, tone: "text-primary" };
  return { text: "без замечаний", tone: "text-muted-foreground" };
}

/** Левая колонка MVP-экрана: файлы пакета + кнопка «Таблица сравнения» (Figma: node 133:36) */
export function MvpFiles({
  files,
  findings,
  selected,
  onSelect,
  onCompare,
}: {
  files: JobFile[] | undefined;
  findings: FindingCard[] | undefined;
  selected: string | null;
  onSelect: (name: string) => void;
  onCompare: () => void;
}) {
  const counts = perFileCounts(findings);

  return (
    <aside className="flex h-full min-h-0 w-[255px] shrink-0 flex-col gap-1.5 rounded-[24px] bg-card px-3 pt-[18px] pb-2.5">
      <div className="flex items-center px-2 pb-2.5">
        <h2 className="text-[15px] leading-[1.5] font-semibold text-ink">
          Файлы пакета
        </h2>
      </div>

      {/* файлов может быть много — список прокручивается, кнопка «Таблица сравнения» остаётся внизу */}
      <div className="-mr-2 flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto pr-2 [scrollbar-gutter:stable]">
        {files?.map((file) => {
          const c = counts.get(file.name);
          const sub = subtitle(file, c?.errors ?? 0, c?.review ?? 0);
          const active = file.name === selected;
          return (
            <button
              key={file.name}
              type="button"
              onClick={() => onSelect(file.name)}
              className={cn(
                "flex w-full shrink-0 items-center rounded-[16px] px-2.5 py-[9px] text-left transition-colors",
                active ? "bg-accent-soft" : "bg-tile hover:bg-muted",
              )}
            >
              <div className="flex min-w-0 flex-1 flex-col gap-px leading-[1.5]">
                <span className="text-[13px] font-semibold text-ink">
                  {file.short}
                </span>
                {isFasFile(file) && (
                  <FasFileBadge role={file.role} className="my-0.5" />
                )}
                <span className={cn("text-[11px] font-medium", sub.tone)}>
                  {sub.text}
                </span>
              </div>
            </button>
          );
        })}
      </div>

      <button
        type="button"
        onClick={onCompare}
        className="flex h-[50px] w-full items-center rounded-[16px] bg-primary px-4 text-left text-[15px] font-semibold text-white transition-colors hover:bg-primary/90"
      >
        Таблица сравнения
      </button>
    </aside>
  );
}
