export const SHIPPING_COUNTRY_OPTIONS = [
  '中国', '美国', '加拿大', '墨西哥', '巴西', '智利', '阿根廷',
  '英国', '德国', '法国', '荷兰', '比利时', '丹麦', '瑞典', '挪威', '芬兰',
  '西班牙', '意大利', '葡萄牙', '波兰', '爱尔兰', '奥地利', '瑞士', '希腊',
  '土耳其', '俄罗斯', '乌克兰',
  '日本', '韩国', '新加坡', '马来西亚', '泰国', '越南', '菲律宾', '印度尼西亚',
  '印度', '澳大利亚', '新西兰',
  '阿联酋', '沙特阿拉伯', '以色列', '埃及', '南非',
]

function normalizedName(name: string) {
  return name.normalize('NFKC').toLowerCase().replace(/[\s.\u200b-\u200d]+/g, '')
}

// Compare whole names and region codes, including countries outside the preset menu.
// Use stable codes for hidden options, preserving the original spelling in the sheet.
const regionCodes = `
  AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
  CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR
  GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP
  KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ
  NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW
  SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ
  UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW
`.trim().split(/\s+/)
const aliases = new Map<string, string>([
  ['usa', 'US'], ['unitedstatesofamerica', 'US'], ['uk', 'GB'], ['uae', 'AE'], ['阿联酋', 'AE'],
  ['印尼', 'ID'], ['沙特', 'SA'], ['turkey', 'TR'], ['turkiye', 'TR'], ['中国台湾', 'TW'],
])
for (const locale of ['zh-CN', 'en']) {
  const names = new Intl.DisplayNames(locale, { type: 'region', fallback: 'none' })
  for (const code of regionCodes) {
    const name = names.of(code)
    if (name) aliases.set(normalizedName(name), code)
    aliases.set(code.toLowerCase(), code)
  }
}

export function destinationCountryKey(name: string) {
  const id = normalizedName(name)
  if (!/\p{L}/u.test(id) || /^(n\/?a|none|null|undefined|unknown|tbc|tbd|无|未知|待定|待确认|未填写|不详)$/.test(id)) return ''
  return aliases.get(id) ?? id
}
