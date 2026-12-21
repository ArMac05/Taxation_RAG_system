// Only for answers saved in history before multi-publication search, whose
// sources and citations use Publication 17 file names. New answers carry
// publication and section names from the API (see Source in api.ts).
const SECTION_NAMES: Record<string, string> = {
  front_1: "What's New",
  part_1: 'Part 1: The Income Tax Return',
  part_2: 'Part 2: Income and Adjustments to Income',
  part_3: 'Part 3: Standard, Itemized, and Other Deductions',
  part_4: 'Part 4: Figuring Your Taxes and Credits',
  chap_1: 'Chapter 1: Filing Information',
  chap_2: 'Chapter 2: Filing Status',
  chap_3: 'Chapter 3: Dependents',
  chap_4: 'Chapter 4: Tax Withholding and Estimated Tax',
  chap_5: 'Chapter 5: Wages, Salaries, and Other Earnings',
  chap_6: 'Chapter 6: Interest Income',
  chap_7: 'Chapter 7: Social Security and Railroad Retirement Benefits',
  chap_8: 'Chapter 8: Other Income',
  chap_9: 'Chapter 9: Individual Retirement Arrangements (IRAs)',
  chap_10: 'Chapter 10: Standard Deduction',
  chap_11: 'Chapter 11: Taxes',
  chap_12: 'Chapter 12: Other Itemized Deductions',
  chap_13: 'Chapter 13: How To Figure Your Tax',
  chap_14: 'Chapter 14: Child Tax Credit and Credit for Other Dependents',
  back_1: 'Back matter',
}

// Replaces names like "pub-17_chap_2.xhtml" anywhere in a piece of text
export function nameSections(text: string): string {
  return text.replace(
    /pub-17_(\w+)\.xhtml/g,
    (fileName, key) => SECTION_NAMES[key] ?? fileName,
  )
}