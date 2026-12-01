# Known differences

Every font has the same letter widths, line heights and spacing rules as the Microsoft font it replaces, so a document breaks its lines and pages in the same places. A few things still differ. They are listed here with their cause and what they affect.

## Bold applied to a SemiBold or Demi font in Word

**Affects:** Aptos SemiBold, Avenir Next LT Pro Demi, Georgia Pro Semibold and Verdana Pro Semibold, only in text where **Bold is also switched on**.

**Cause:** these four are Microsoft 365 cloud fonts. When Bold is applied on top of them, Word draws a simulated (faked) bold version that is slightly wider, so the text takes more room and lines can break later. Word does not do this for fonts installed on the computer, including Microsoft's own Segoe UI Semibold, and no other program does it.

**What it means for you:**

- In LibreOffice, and anywhere else these fonts stand in for the Microsoft ones, the document lays out exactly as it does with the Microsoft fonts in the same program.
- Only a document that uses this combination and is moved between Word and another program can break lines differently, and it does so with the Microsoft fonts too.
- Regular, italic and normal bold text is not affected.

## Characters no open font has

**Affects:** private-use characters some Microsoft fonts carry, such as the Apple logo (U+F8FF) in some fonts.

**Cause:** these are not standard Unicode characters, and no openly licensed font has them.

**What it means for you:** they are shown from a fallback font. They keep their width, so the layout does not change.

## Symbol fonts: pictures from open symbol fonts

**Affects:** the replacements for Symbol (Countersign), Wingdings, Wingdings 2 and Wingdings 3 (Shearwater, Shearwater 2, Shearwater 3), Webdings (Skein) and Segoe UI Symbol (Casement Signs).

**Cause:** each picture is the Unicode character the Unicode Consortium mapped it to, drawn from open fonts (mostly Noto Sans Symbols 2, Noto Sans Symbols, Noto Emoji, Noto Sans Math and STIX Two Math). Those fonts were not designed together, so the pictures look less uniform than Microsoft's, and many are drawn in a different style (for example a filled flag where Microsoft's is an outline). Pictures keep their proportions; where one is wider than its slot it is narrowed a little. The widths and line spacing match exactly.

**What it means for you:** bullets, check boxes and arrows inserted from these fonts show the right symbol in the right place, and lines break the same way. Some symbols look different.

## Symbol characters with no open equivalent

**Affects:**

- Wingdings 0xFF (the Windows logo): it has no Unicode character.
- Symbol 0x60 (the radical extender): Unicode has no separate character for it.
- Segoe UI Symbol: 293 Microsoft private-use icons, and about 115 enclosed and squared CJK characters (for example U+1F210 to U+1F23B and U+3248 to U+324F), which would need a CJK font.

**Cause:** no openly licensed font has these.

**What it means for you:** they are blank but keep their width, so the layout does not change.

## Segoe UI Symbol in LibreOffice 24.2 and earlier

**Affects:** letters Segoe UI Symbol does not have (for example Cyrillic), in LibreOffice 24.2 and earlier on a computer that also has Segoe UI or its replacement.

**Cause:** LibreOffice draws such letters from another font, and which one changed between versions: with Microsoft's fonts it was Segoe UI in 24.2 and is DejaVu Sans in 26.2 and 26.8. Our replacement follows 26.2 and later.

**What it means for you:** in 24.2 and earlier those letters can have other widths, so lines containing them can break in other places. The symbols are not affected.

## Characters added in recent Unicode versions

**Affects:** a few characters the Microsoft fonts added recently, such as the Saudi riyal sign (U+20C1) in Calibri Light, Consolas and Segoe UI, two Armenian marks (U+058B, U+058C) in Calibri Light, and U+20C3, U+20C4, U+1CBB, U+1CBC and U+FE58 in Segoe UI.

**Cause:** the open base fonts don't have them yet.

**What it means for you:** they are blank but keep their width.

## Letter shapes

**Affects:** all fonts.

**Cause:** every letter is drawn from an openly licensed font, so it looks like that font, not like the Microsoft one. Where the Microsoft font draws a letter much wider or narrower, the letter is stretched or squeezed to fit, with its strokes kept at the same weight. A few letters differ more visibly. For example, the J in the Gill Sans replacements (Rill and Rill Nova) sits on the baseline, while the Microsoft J drops below it.

**What it means for you:** documents look slightly different but lay out the same. If a letter looks wrong, please open an issue with a screenshot.
