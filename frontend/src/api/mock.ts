// Демо-данные из макета (Figma, экраны 01 и 02) для работы без бэкенда: npm run dev:mock.
// Решения по замечаниям хранятся в памяти и пересчитывают счётчики, как это делает сервер.
import type { Api } from './client'
import { EIS_PER_PAGE, makeEis } from './mockEis'
import type {
  Decision,
  DocBlock,
  DocSegment,
  FindingCard,
  JobFile,
  MatrixCell,
  MatrixData,
  NormItem,
  PackageDetail,
  PackageItem,
  PackageStatus,
  SegmentMark,
  UploadFileInfo,
} from './types'

const STATUS_RU: Record<PackageStatus, string> = {
  new: 'Не проверялся',
  checking: 'Проверяется',
  has_errors: 'Есть ошибки',
  review: 'Нужно проверить',
  clean: 'Без ошибок',
  returned: 'Возвращён заказчику',
  failed: 'Ошибка проверки',
}

function pkg(p: Partial<PackageItem> & Pick<PackageItem, 'id' | 'title' | 'status' | 'created_at'>): PackageItem {
  return {
    purchase_number: null,
    customer: null,
    object_type: null,
    files_count: 0,
    counts: { errors: 0, review: 0, scans: 0, norms_bad: 0 },
    progress: null,
    job_id: null,
    updated_at: p.created_at,
    status_ru: STATUS_RU[p.status],
    ...p,
  }
}

const packages: PackageItem[] = [
  pkg({
    id: 'kheta',
    title: 'Котельная и ЛОС, пос. Хета',
    purchase_number: '0119200000126004512',
    customer: 'КГКУ «УКС»',
    object_type: 'котельная',
    files_count: 6,
    status: 'has_errors',
    counts: { errors: 4, review: 3, scans: 2, norms_bad: 2 },
    job_id: 'job-kheta',
    created_at: '2026-12-09T10:42:00',
  }),
  pkg({
    id: 'dudinka',
    title: 'Капремонт школы № 3, г. Дудинка',
    purchase_number: '0119300011926000087',
    customer: 'МКУ «Управление образования»',
    object_type: 'школа',
    files_count: 9,
    status: 'has_errors',
    counts: { errors: 2, review: 0, scans: 1, norms_bad: 0 },
    job_id: 'job-dudinka',
    created_at: '2026-12-09T09:15:00',
  }),
  pkg({
    id: 'khatanga',
    title: 'Модульная амбулатория, пос. Хатанга',
    purchase_number: '0119200000126004498',
    customer: 'Минздрав края',
    object_type: 'амбулатория',
    files_count: 7,
    status: 'checking',
    progress: { step: 'Сверка требований', percent: 60, stage: 'check' },
    created_at: '2026-12-09T10:51:00',
  }),
  pkg({
    id: 'dikson',
    title: 'Реконструкция ДК, пос. Диксон',
    purchase_number: '0119300004926000031',
    customer: 'Администрация пос. Диксон',
    object_type: 'дом культуры',
    files_count: 8,
    status: 'returned',
    counts: { errors: 5, review: 0, scans: 0, norms_bad: 3 },
    job_id: 'job-dikson',
    created_at: '2026-12-07T16:48:00',
  }),
  pkg({
    id: 'karaul',
    title: 'Котельная, пос. Караул',
    purchase_number: '0119200000126004377',
    customer: 'КГКУ «УКС»',
    object_type: 'котельная',
    files_count: 5,
    status: 'clean',
    job_id: 'job-karaul',
    created_at: '2026-12-06T12:03:00',
  }),
]

// ---------- пакет «Хета»: файлы, текст, замечания ----------

const F_OPIS = 'Описание объекта закупки.docx'
const F_P1 = 'Приложение 1 к ТЗ Описание предмета.docx'
const F_P11 = 'Приложение 1.1 к ТЗ План школы.pdf'
const F_P2 = 'Приложение 2 к ТЗ Котельная Хета.doc'
const F_P22 = 'Приложение 2.2 Сертификат угля.pdf'
const F_P3 = 'Приложение 3 к ТЗ ЛОС.docx'

const files: Omit<JobFile, 'findings'>[] = [
  { name: F_OPIS, short: 'Описание объекта закупки', status: 'parsed', segments: 6, note: '' },
  { name: F_P1, short: 'Прил. 1 Описание предмета', status: 'parsed', segments: 3, note: '' },
  { name: F_P11, short: 'Прил. 1.1 План школы', status: 'skipped_graphic', segments: 0, note: 'скан — текст не распознать' },
  { name: F_P2, short: 'Прил. 2 Котельная Хета', status: 'converted', segments: 19, note: '' },
  { name: F_P22, short: 'Прил. 2.2 Сертификат угля', status: 'skipped_graphic', segments: 0, note: 'скан — текст не распознать' },
  { name: F_P3, short: 'Прил. 3 ЛОС', status: 'parsed', segments: 37, note: '' },
]

type RawSegment = Omit<DocSegment, 'n' | 'marks' | 'kind'> & { file: string; kind?: string }

const seg = (file: string, segment_id: string, section: string, text: string, page: number | null = null): RawSegment => {
  const m = /^(\d+(?:\.\d+)+)\.?\s/.exec(text)
  return { file, segment_id, section, text, page, where: m ? `п. ${m[1]}` : section }
}

/** Плоская таблица, как её сейчас отдаёт бэкенд: kind=table и «файл#t{таблица}r{строка}c{ячейка}p0» */
const flatTable = (file: string, t: number, section: string, rows: string[][]): RawSegment[] =>
  rows.flatMap((cells, r) =>
    cells.map((text, c) => ({
      file, kind: 'table', segment_id: `${file}#t${t}r${r}c${c}p0`, section: rows[r][0] || section, text, page: null,
      where: `табл. ${t + 1}, стр. ${r + 1}`,
    })),
  )

/** Размеченный файл (ZAKUP-110, ZAKUP-111): у каждого сегмента тип блока */
const blk = (s: RawSegment, block: DocBlock): RawSegment => ({ ...s, block })
const heading = (file: string, id: string, text: string, level: number) => blk(seg(file, id, text, text), { type: 'heading', level })
const para = (file: string, id: string, section: string, text: string) => blk(seg(file, id, section, text), { type: 'paragraph' })
const item = (file: string, id: string, section: string, text: string) =>
  blk(seg(file, id, section, text), { type: 'list_item', level: 0, marker: '—' })
const cells = (file: string, t: number, section: string, rows: string[][]): RawSegment[] =>
  flatTable(file, t, section, rows).map((s) => {
    const [, r, c] = /r(\d+)c(\d+)/.exec(s.segment_id)!
    return { ...s, block: { type: 'table_cell', table: { index: t, row: +r, col: +c, header: r === '0' } } }
  })

// чертёж для демо: технологическая схема ЛОС
const LOS_SCHEME = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="760" height="260" viewBox="0 0 760 260" font-family="Arial" font-size="13">
<rect width="760" height="260" fill="#fff"/><g fill="none" stroke="#222" stroke-width="1.5">
<rect x="20" y="90" width="120" height="70"/><rect x="200" y="70" width="180" height="110"/><line x1="290" y1="70" x2="290" y2="180" stroke-dasharray="5 4"/>
<rect x="440" y="90" width="120" height="70"/><rect x="620" y="90" width="120" height="70"/>
<path d="M140 125h60M380 125h60M560 125h60M0 125h20"/><path d="M190 120l10 5-10 5M430 120l10 5-10 5M610 120l10 5-10 5"/>
<path d="M245 180v40h-170v-60" stroke-dasharray="5 4"/></g>
<g fill="#222" text-anchor="middle"><text x="80" y="122">Решётка-</text><text x="80" y="138">дробилка</text>
<text x="245" y="122">Аэротенк</text><text x="335" y="122">Вторичный</text><text x="335" y="138">отстойник</text>
<text x="500" y="122">УФ-обеззара-</text><text x="500" y="138">живание</text><text x="680" y="122">Выпуск</text><text x="680" y="138">в водоём</text>
<text x="160" y="236" font-size="11">возврат активного ила</text><text x="380" y="30" font-size="15" font-weight="bold">Q = 50 м³/сут</text></g></svg>`)}`

const SEC_P2 = '3. Технические требования к котельной'
const segments: RawSegment[] = [
  seg(F_OPIS, 'f1:p38', '2. Характеристики объекта', '2.1. Объект закупки — строительство блочно-модульной котельной и локальных очистных сооружений в пос. Хета.'),
  seg(F_OPIS, 'f1:p40', '2. Характеристики объекта', '2.3. Установленная мощность котельной — 0,4 МВт. Котельная работает в автоматическом режиме без постоянного присутствия персонала.'),
  seg(F_OPIS, 'f1:p44', '2. Характеристики объекта', '2.7. Высота помещения котельной — не менее 2,75 м.'),
  seg(F_OPIS, 'f1:p52', '4. Требования к материалам', '4.1. Все материалы и оборудование должны быть новыми, не бывшими в употреблении.'),
  seg(F_OPIS, 'f1:p53', '4. Требования к материалам', '4.2. Подрядчик обязан использовать качественные материалы, обеспечивающие надёжную работу объекта.'),
  seg(F_OPIS, 'f1:p54', '4. Требования к материалам', '4.3. Поставляемое оборудование сопровождается паспортами и сертификатами соответствия.'),

  seg(F_P1, 'f2:p10', '1. Общие сведения', '1.1. Настоящее приложение описывает состав работ по объекту закупки.'),
  seg(F_P1, 'f2:p11', '1. Общие сведения', '1.2. Работы выполняются в соответствии с проектной документацией и действующими нормами.'),
  seg(F_P1, 'f2:p12', '1. Общие сведения', '1.3. Срок выполнения работ — до 30 сентября 2027 года.'),

  seg(F_P2, 'f4:p118', SEC_P2, '3.1. Котельная оснащается тремя водогрейными котлами на твёрдом топливе номинальной тепловой мощностью 0,1 МВт каждый. Суммарная установленная мощность котельной — 0,3 МВт.', 3),
  ...flatTable(F_P2, 0, SEC_P2, [
    ['Параметр', 'Значение'],
    ['Количество котлов, шт.', '3'],
    ['Тепловая мощность одного котла, МВт', '0,1'],
    ['Суммарная мощность, МВт', '0,3'],
    ['Топливо', 'каменный уголь марки ДПК'],
  ]),
  seg(F_P2, 'f4:p119', SEC_P2, '3.2. Топливо — каменный уголь марки ДПК по ГОСТ 32464-2013. Запас топлива на складе — не менее 30 суток работы котельной.', 3),
  seg(F_P2, 'f4:p120', SEC_P2, '3.3. Расчётная температура наружного воздуха принимается по СНиП 23-01-99 «Строительная климатология».', 3),
  seg(F_P2, 'f4:p121', SEC_P2, '3.4. Высота помещения котельной в чистоте — не менее 2,70 м.', 3),
  seg(F_P2, 'f4:p122', SEC_P2, '3.5. Гарантийный ремонт оборудования производится в течение 20 (двадцати) календарных дней с момента уведомления Заказчиком.', 3),
  seg(F_P2, 'f4:p123', SEC_P2, '3.6. Автоматика безопасности котлов отключает подачу топлива при температуре теплоносителя выше 95 °С и при падении давления ниже 0,1 МПа.', 3),
  seg(F_P2, 'f4:p130', '4. Требования к топливному складу', '4.1. Склад угля — закрытого типа, на расстоянии не менее 15 м от здания котельной.', 4),
  seg(F_P2, 'f4:p131', '4. Требования к топливному складу', '4.2. Площадка склада имеет твёрдое покрытие и уклон для отвода поверхностных вод.', 4),
  seg(F_P2, 'f4:p190', '9. Приложения', '9.1. Принципиальная тепловая схема котельной — лист 12.', 12),

  heading(F_P3, 'f6:p1', 'Приложение 3 к техническому заданию. Локальные очистные сооружения', 1),
  heading(F_P3, 'f6:p19', '1. Общие сведения', 2),
  blk(seg(F_P3, 'f6:p20', '1. Общие сведения', '1.3. Наружные сети канализации проектируются по СНиП 2.04.03-85 «Канализация. Наружные сети и сооружения».'), { type: 'paragraph' }),
  heading(F_P3, 'f6:p30', '2. Производительность', 2),
  para(F_P3, 'f6:p31', '2. Производительность', '2.1. Общая производительность очистных сооружений — 50 м³/сут.'),
  para(F_P3, 'f6:p32', '2. Производительность', '2.2. Очистные сооружения состоят из двух технологических линий производительностью 20 м³/сут каждая.'),
  para(F_P3, 'f6:p33', '2. Производительность', '2.3. В состав каждой линии входят:'),
  item(F_P3, 'f6:p34', '2. Производительность', 'решётка-дробилка;'),
  item(F_P3, 'f6:p35', '2. Производительность', 'аэротенк со вторичным отстойником;'),
  item(F_P3, 'f6:p36', '2. Производительность', 'установка ультрафиолетового обеззараживания.'),
  heading(F_P3, 'f6:p40', '3. Состав сточной воды', 2),
  para(F_P3, 'f6:p41', '3. Состав сточной воды', 'Таблица 1. Концентрации загрязнений до и после очистки'),
  ...cells(F_P3, 0, '3. Состав сточной воды', [
    ['Показатель', 'До очистки, мг/л', 'После очистки, мг/л', 'Норматив сброса, мг/л'],
    ['Взвешенные вещества', '250', '3,0', '3,25'],
    ['БПК₅', '200', '3,0', '3,0'],
    ['Азот аммонийный', '25', '0,4', '0,4'],
    ['Фосфаты (по P)', '8', '0,2', '0,2'],
  ]),
  heading(F_P3, 'f6:p50', '4. Технологическая схема', 2),
  blk(seg(F_P3, 'f6:p51', '4. Технологическая схема', 'Рис. 1. Принципиальная технологическая схема очистных сооружений'), {
    type: 'image', image: { src: LOS_SCHEME, alt: 'Технологическая схема ЛОС', width: 760, height: 260 },
  }),
  heading(F_P3, 'f6:p59', '6. Гарантийные обязательства', 2),
  para(F_P3, 'f6:p60', '6. Гарантийные обязательства', '6.1. Гарантийный ремонт выполняется не позднее 14 рабочих дней с момента уведомления.'),
  para(F_P3, 'f6:p61', '6. Гарантийные обязательства', '6.2. Гарантийный срок на оборудование — не менее 24 месяцев.'),
]

const findings: FindingCard[] = [
  {
    finding_id: 'F1', n: 1, type: 'value_mismatch', severity: 'error',
    title: 'В двух файлах разная мощность котельной',
    title_raw: 'Мощность котельной: 0,4 МВт ≠ 0,3 МВт',
    kind_ru: 'Ошибка · противоречие между файлами',
    what_written: [
      { file: F_OPIS, short: 'Описание объекта', where: 'п. 2.3', quote: 'установленная мощность котельной — 0,4 МВт', value: '0,4 МВт', segment_id: 'f1:p40' },
      { file: F_P2, short: 'Прил. 2 Котельная', where: 'п. 3.1', quote: 'три котла… мощностью 0,1 МВт каждый', value: '0,3 МВт', segment_id: 'f4:p118' },
      { file: F_P2, short: 'Прил. 2 Котельная', where: 'табл. 1, стр. 4', quote: 'Суммарная мощность, МВт — 0,3', value: '0,3 МВт', segment_id: `${F_P2}#t0r3c1p0` },
    ],
    calculation: '3 × 0,1 МВт = 0,3 МВт ≠ 0,4 МВт',
    how_to_fix: { text: 'В «Описании объекта», п. 2.3 заменить «0,4 МВт» на «0,3 МВт»', verified: true, verified_note: 'после правки противоречий нет', fix_group: 'g1' },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F2', n: 2, type: 'norm_status', severity: 'review',
    title: 'СНиП 23-01-99 больше не действует',
    title_raw: 'СНиП 23-01-99: заменён',
    kind_ru: 'Нужно проверить · устаревший НПА',
    what_written: [
      { file: F_P2, short: 'Прил. 2 Котельная', where: 'п. 3.3', quote: 'принимается по СНиП 23-01-99 «Строительная климатология»', value: null, segment_id: 'f4:p120' },
    ],
    calculation: '',
    how_to_fix: { text: 'Заменить ссылку на СП 131.13330.2020 «Строительная климатология»', verified: true, verified_note: 'СП 131.13330.2020 действует', fix_group: 'g2' },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F3', n: 3, type: 'value_mismatch', severity: 'error',
    title: 'Разная высота помещений: 2,70 и 2,75 м',
    title_raw: 'Высота помещения котельной: 2,75 м ≠ 2,70 м',
    kind_ru: 'Ошибка · противоречие между файлами',
    what_written: [
      { file: F_OPIS, short: 'Описание объекта', where: 'п. 2.7', quote: 'высота помещения котельной — не менее 2,75 м', value: '2,75 м', segment_id: 'f1:p44' },
      { file: F_P2, short: 'Прил. 2', where: 'п. 3.4', quote: 'высота помещения котельной в чистоте — не менее 2,70 м', value: '2,70 м', segment_id: 'f4:p121' },
    ],
    calculation: '',
    how_to_fix: { text: 'В «Прил. 2», п. 3.4 заменить «2,70 м» на «2,75 м»', verified: true, verified_note: 'после правки противоречий нет', fix_group: 'g3' },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F4', n: 4, type: 'unit_mismatch', severity: 'error',
    title: 'Срок ремонта: 20 календ. или 14 раб. дней?',
    title_raw: 'Срок гарантийного ремонта: 20 календарных дней ≠ 14 рабочих дней',
    kind_ru: 'Ошибка · разные единицы срока',
    what_written: [
      { file: F_P2, short: 'Прил. 2', where: 'п. 3.5', quote: 'в течение 20 (двадцати) календарных дней', value: '20 кал. дн.', segment_id: 'f4:p122' },
      { file: F_P3, short: 'Прил. 3 ЛОС', where: 'п. 6.1', quote: 'не позднее 14 рабочих дней', value: '14 раб. дн.', segment_id: 'f6:p60' },
    ],
    calculation: '',
    how_to_fix: { text: 'Указать один срок в обоих файлах, например «14 рабочих дней»', verified: false, verified_note: '', fix_group: null },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F5', n: 5, type: 'arithmetic', severity: 'error',
    title: 'Производительность ЛОС не сходится с составом',
    title_raw: 'Производительность ЛОС: 2 × 20 м³/сут ≠ 50 м³/сут',
    kind_ru: 'Ошибка · не сходится с составом',
    what_written: [
      { file: F_P3, short: 'Прил. 3 ЛОС', where: 'п. 2.1', quote: 'общая производительность очистных сооружений — 50 м³/сут', value: '50 м³/сут', segment_id: 'f6:p31' },
      { file: F_P3, short: 'Прил. 3 ЛОС', where: 'п. 2.2', quote: 'двух технологических линий производительностью 20 м³/сут каждая', value: '40 м³/сут', segment_id: 'f6:p32' },
    ],
    calculation: '2 × 20 м³/сут = 40 м³/сут ≠ 50 м³/сут',
    how_to_fix: { text: 'В «Прил. 3», п. 2.1 заменить «50 м³/сут» на «40 м³/сут»', verified: true, verified_note: 'после правки противоречий нет', fix_group: 'g5' },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F6', n: 6, type: 'vague_requirement', severity: 'review',
    title: 'Требование нельзя проверить: «качественные материалы»',
    title_raw: 'Неизмеримая формулировка: «качественные материалы»',
    kind_ru: 'Нужно проверить · неизмеримая формулировка',
    what_written: [
      { file: F_OPIS, short: 'Описание объекта', where: 'п. 4.2', quote: 'использовать качественные материалы', value: null, segment_id: 'f1:p53' },
    ],
    calculation: '',
    how_to_fix: { text: 'Указать измеримые характеристики материалов или ГОСТ, которому они соответствуют', verified: false, verified_note: '', fix_group: null },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
  {
    finding_id: 'F7', n: 7, type: 'norm_status', severity: 'review',
    title: 'СНиП 2.04.03-85 больше не действует',
    title_raw: 'СНиП 2.04.03-85: заменён',
    kind_ru: 'Нужно проверить · устаревший НПА',
    what_written: [
      { file: F_P3, short: 'Прил. 3 ЛОС', where: 'п. 1.3', quote: 'проектируются по СНиП 2.04.03-85', value: null, segment_id: 'f6:p20' },
    ],
    calculation: '',
    how_to_fix: { text: 'Заменить ссылку на СП 32.13330.2018 «Канализация. Наружные сети и сооружения»', verified: true, verified_note: 'СП 32.13330.2018 действует', fix_group: 'g7' },
    risk: '', decision: 'open', decision_comment: null, sources: [],
  },
]

const norms: NormItem[] = [
  { code: 'СНиП 23-01-99', status: 'replaced', replaced_by: 'СП 131.13330.2020', title: 'Строительная климатология', action: 'заменить на СП 131.13330.2020' },
  { code: 'СНиП 2.04.03-85', status: 'replaced', replaced_by: 'СП 32.13330.2018', title: 'Канализация. Наружные сети и сооружения', action: 'заменить на СП 32.13330.2018' },
  { code: 'ГОСТ 32464-2013', status: 'active', replaced_by: null, title: 'Угли бурые, каменные и антрацит', action: '' },
]

// ---------- пересчёт, как на сервере (views.counts / package_status) ----------

// как views.is_open: открыто только то, по чему ещё нет решения
const isOpen = (f: FindingCard) => f.decision === 'open'

function recount(): PackageItem {
  const p = packages[0]
  const open = findings.filter(isOpen)
  p.counts = { ...p.counts, errors: open.filter((f) => f.severity === 'error').length, review: open.filter((f) => f.severity !== 'error').length }
  if (p.status !== 'returned') p.status = p.counts.errors ? 'has_errors' : p.counts.review ? 'review' : 'clean'
  p.status_ru = STATUS_RU[p.status]
  p.updated_at = new Date().toISOString()
  return p
}

function marksFor(segmentId: string): SegmentMark[] {
  return findings
    .filter((f) => f.what_written.some((w) => w.segment_id === segmentId))
    .map((f) => ({ finding_id: f.finding_id, severity: f.severity, n: f.n, decision: f.decision }))
}

const wait = <T,>(value: T, ms = 150): Promise<T> =>
  new Promise((resolve) => setTimeout(() => resolve(structuredClone(value)), ms))

function notFound(what: string): Promise<never> {
  return new Promise((_, reject) => setTimeout(() => reject(new Error(`${what} не найден в демо-данных`)), 150))
}

const PERIOD_DAYS = { today: 1, week: 7, month: 31 } as const
const NOW = new Date('2026-12-09T12:00:00')

// Таблица сравнения (экран S3) — форма ответа GET /api/jobs/{id}/matrix
const mcell = (value: string, where: string, bad = true): MatrixCell => ({ value, where, segment_id: '', quote: '', bad, more: [] })
const matrix: MatrixData = {
  files: ['Описание объекта', 'Прил. 2 Котельная', 'Прил. 3 ЛОС'],
  files_full: ['Описание объекта закупки.docx', 'Приложение 2 к ТЗ Котельная.docx', 'Приложение 3 к ТЗ ЛОС.docx'],
  rows: [
    { parameter: 'Срок гарантийного ремонта', result: { text: 'разные виды дней', tone: 'error' }, finding_ids: [], cells: [mcell('20 календарных дней', 'п. 7.2'), mcell('20 календарных дней', 'п. 3.5'), mcell('14 рабочих дней', 'п. 6.1')] },
    { parameter: 'Мощность котельной', result: { text: 'не сходится', tone: 'error' }, finding_ids: ['F1'], cells: [mcell('0,4 МВт', 'п. 2.3'), mcell('3 × 0,1 = 0,3 МВт', 'п. 3.1'), null] },
    { parameter: 'Производительность ЛОС', result: { text: 'разные значения', tone: 'error' }, finding_ids: [], cells: [mcell('11,0 м³/сут', 'п. 3.1'), null, mcell('5,0 м³/сут', 'п. 1.2')] },
    { parameter: 'Высота помещений', result: { text: 'разные значения', tone: 'error' }, finding_ids: [], cells: [mcell('не менее 2,75 м', 'п. 4.2'), mcell('не менее 2,70 м', 'п. 3.4'), null] },
    { parameter: 'Срок замены оборудования', result: { text: 'разные сроки', tone: 'error' }, finding_ids: [], cells: [mcell('20 календарных дней', 'п. 7.3'), null, mcell('не более 30 дней', 'п. 2.4')] },
    { parameter: 'Гарантийный срок', result: { text: 'совпадает', tone: 'ok' }, finding_ids: [], cells: [mcell('24 мес.', 'п. 6.1', false), mcell('24 мес.', 'п. 7.1', false), mcell('24 мес.', 'п. 5.1', false)] },
    { parameter: 'Срок поставки', result: { text: 'совпадает', tone: 'ok' }, finding_ids: [], cells: [mcell('до 31.08.2026', 'п. 1.4', false), mcell('до 31.08.2026', 'п. 2.1', false), mcell('до 31.08.2026', 'п. 1.3', false)] },
  ],
  counts: { all: 7, diff: 5, same: 2 },
}

// признак «читается» по расширению — как reviser/mock_api.py _readable
function readableOf(name: string, size: number): UploadFileInfo {
  const ext = /\.[^.]+$/.exec(name)?.[0].toLowerCase() ?? ''
  if (ext === '.docx' || ext === '.pdf') return { name, size, readable: 'ok', note: 'прочитаем' }
  if (ext === '.doc') return { name, size, readable: 'convert', note: 'старый формат — переведём в DOCX' }
  return { name, size, readable: 'unsupported', note: `формат ${ext || 'без расширения'} не читаем — сохраните в DOCX или PDF` }
}

const eis = makeEis(packages)

export const mockApi: Api = {
  packages(q) {
    const statuses = q.status?.split(',').filter(Boolean)
    const needle = q.q?.trim().toLowerCase()
    const items = packages.filter((p) => {
      if (statuses?.length && !statuses.includes(p.status)) return false
      if (q.customer && p.customer !== q.customer) return false
      if (q.object && p.object_type !== q.object) return false
      if (q.period && q.period !== 'all' && NOW.getTime() - new Date(p.created_at).getTime() > PERIOD_DAYS[q.period] * 864e5) return false
      if (needle && ![p.title, p.purchase_number, p.customer].some((v) => v?.toLowerCase().includes(needle))) return false
      return true
    })
    return wait({ items, total: items.length, page: 1, per_page: 200 })
  },
  summary: () =>
    // как на макете: в базе 12 пакетов, в списке показаны последние
    wait({ has_errors: 4, checking: 2, clean_week: 5, norms_bad_packages: 2, norms_bad: 5, total: 12 }),
  filters: () =>
    wait({
      customers: [...new Set(packages.map((p) => p.customer!))].sort(),
      objects: [...new Set(packages.map((p) => p.object_type!))].sort(),
      statuses: (['has_errors', 'checking', 'review', 'clean', 'returned'] as const).map((id) => ({ id, label: STATUS_RU[id] })),
    }),
  package(id) {
    const p = packages.find((x) => x.id === id)
    if (!p) return notFound('Пакет')
    const detail: PackageDetail = {
      ...p,
      checked_at: p.job_id ? p.created_at : null,
      tabs: p.id === 'kheta' ? { document: p.counts.errors + p.counts.review, matrix: 5, etalon: null, norms: 2 } : null,
      job: p.id === 'kheta' ? { id: 'job-kheta', stage: 'done', error: null, mode: 'full' } : undefined,
    }
    return wait(detail)
  },
  returnPackage(id) {
    const p = packages.find((x) => x.id === id)
    if (!p) return notFound('Пакет')
    p.status = 'returned'
    p.status_ru = STATUS_RU.returned
    return wait(p)
  },
  patchPackage(id, fields) {
    const p = packages.find((x) => x.id === id)
    if (!p) return notFound('Пакет')
    const clean = Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, v?.trim() || null]))
    if ('title' in clean && !clean.title) return Promise.reject(new Error('Название пакета не может быть пустым'))
    if (clean.purchase_number) {
      clean.purchase_number = clean.purchase_number.replace(/^№\s*|\s+/g, '')
      if (!/^\d{19}$/.test(clean.purchase_number)) return Promise.reject(new Error('Номер закупки — 19 цифр'))
    }
    Object.assign(p, clean, { updated_at: new Date().toISOString() })
    return wait(p)
  },
  jobFiles() {
    const perFile = new Map<string, number>()
    for (const f of findings.filter(isOpen)) for (const name of new Set(f.what_written.map((w) => w.file))) perFile.set(name, (perFile.get(name) ?? 0) + 1)
    return wait({ files: files.map((f) => ({ ...f, findings: perFile.get(f.name) ?? 0 })) })
  },
  segments(_jobId, file) {
    const f = files.find((x) => x.name === file)
    if (!f) return notFound('Файл')
    const list = segments
      .filter((s) => s.file === file)
      .map(({ file: _file, kind, ...s }, i): DocSegment => ({
        ...s, n: i + 1, kind: kind ?? (s.page ? 'pdf' : 'para'), marks: marksFor(s.segment_id),
      }))
    return wait({ file, short: f.short, segments: list })
  },
  findings: () => wait({ items: findings, total: findings.length }),
  norms: () =>
    wait({
      counts: { total: norms.length, bad: 2, not_found: 0, active: 1, unchecked: 0 },
      items: norms,
    }),
  matrix: () => wait(matrix),
  uploadPackage(up) {
    const list = up.map((f) => readableOf(f.name, f.size))
    const id = `up-${Math.random().toString(36).slice(2, 8)}`
    packages.unshift(
      pkg({
        id,
        title: 'Новый пакет',
        status: 'checking',
        files_count: list.filter((f) => f.readable !== 'unsupported').length,
        progress: { step: 'разбор файлов', percent: 10, stage: 'parse' },
        created_at: new Date().toISOString(),
      }),
    )
    return wait({ id, files: list })
  },
  checkPackage(id) {
    const p = packages.find((x) => x.id === id)
    if (p) {
      p.status = 'checking'
      p.status_ru = STATUS_RU.checking
    }
    return wait({ job_id: `job-${id}` })
  },
  decide(_jobId, findingId, decision: Decision, comment) {
    const f = findings.find((x) => x.finding_id === findingId)
    if (!f) return notFound('Замечание')
    f.decision = decision
    f.decision_comment = decision === 'dismissed' ? comment || null : null
    return wait({ finding: f, package: recount() })
  },
  reviewZipUrl: () => null,
  reportUrl: () => null,
  eisStats: (q) => wait(eis.stats(q)),
  eisNotices: (q) => wait(eis.notices(q, EIS_PER_PAGE)),
}
