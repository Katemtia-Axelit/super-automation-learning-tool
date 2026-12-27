# Self-hosted font provenance (issue #60 / PR #143)

Downloaded 2026-12-27 from official Google Fonts endpoints. Licenses: SIL Open Font License 1.1
(copies saved alongside these files as `OFL-*.txt`). No asset was copied from the local
unverified `static/vendor/fonts/` directory.

CSS endpoint (HTTP 200, `User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36`):
`https://fonts.googleapis.com/css2?family=Cinzel+Decorative:wght@400;700&family=Cinzel:wght@400;500;600;700&family=Cormorant+Garamond:ital,wght@0,400;0,500;0,600;0,700;1,400&display=swap`

Only the official `latin` subset WOFF2 slices are bundled (matching the `unicode-range`
selection the browser previously received from `fonts.googleapis.com`).

## Distinct upstream WOFF2 binaries

| Google Fonts version / official URL | Bytes | SHA-256 |
|---|---:|---|
| `cinzel/v26` — `https://fonts.gstatic.com/s/cinzel/v26/8vIJ7ww63mVu7gt79mT7.woff2` | 25904 | `09941FB1C169C38FD414536B37690057FC01B3117A5C63DD6571186540C8F370` |
| `cinzeldecorative/v19` — `https://fonts.gstatic.com/s/cinzeldecorative/v19/daaCSScvJGqLYhG8nNt8KPPswUAPni7TTMw.woff2` | 14416 | `97D28BF5A628C4F0305A6F837E85D5AE7DBF44485F04D2A4CADA8D7810C9BB03` |
| `cinzeldecorative/v19` — `https://fonts.gstatic.com/s/cinzeldecorative/v19/daaHSScvJGqLYhG8nNt8KPPswUAPniZoadlESTE.woff2` | 15488 | `0826D61DA654AC987A9F0046CDC6BCB95EBA7F8D2D20F93531D51D008FEDEA14` |
| `cormorantgaramond/v21` — `https://fonts.gstatic.com/s/cormorantgaramond/v21/co3bmX5slCNuHLi8bLeY9MK7whWMhyjYqXtK.woff2` | 37640 | `D80DF8FF5AECD299A61549F9E29AB1ED0B9B05F4EA71D50FE978E07D5240B235` |
| `cormorantgaramond/v21` — `https://fonts.gstatic.com/s/cormorantgaramond/v21/co3smX5slCNuHLi8bLeY9MK7whWMhyjYrGFEsdtdc62E6zd58jD-iNM8.woff2` | 23660 | `E48E58027030DF56869B795CA6F19B7012158275F7AD7CDE1900B4A0B68D02E2` |

Cinzel (`wght` 400–900) and Cormorant Garamond normal (`wght` 300–700) are official variable
fonts; multiple `@font-face` weights share one upstream latin WOFF2 slice while `theme.css`
keeps all eleven declared faces.

## Declared files (11)

| File | Family / style / weight | Upstream version | SHA-256 |
|---|---|---|---|
| `cinzel-400-normal.woff2` | Cinzel normal 400 | `cinzel/v26` | `09941FB1C169C38FD414536B37690057FC01B3117A5C63DD6571186540C8F370` |
| `cinzel-500-normal.woff2` | Cinzel normal 500 | `cinzel/v26` | `09941FB1C169C38FD414536B37690057FC01B3117A5C63DD6571186540C8F370` |
| `cinzel-600-normal.woff2` | Cinzel normal 600 | `cinzel/v26` | `09941FB1C169C38FD414536B37690057FC01B3117A5C63DD6571186540C8F370` |
| `cinzel-700-normal.woff2` | Cinzel normal 700 | `cinzel/v26` | `09941FB1C169C38FD414536B37690057FC01B3117A5C63DD6571186540C8F370` |
| `cinzel-decorative-400-normal.woff2` | Cinzel Decorative normal 400 | `cinzeldecorative/v19` | `97D28BF5A628C4F0305A6F837E85D5AE7DBF44485F04D2A4CADA8D7810C9BB03` |
| `cinzel-decorative-700-normal.woff2` | Cinzel Decorative normal 700 | `cinzeldecorative/v19` | `0826D61DA654AC987A9F0046CDC6BCB95EBA7F8D2D20F93531D51D008FEDEA14` |
| `cormorant-garamond-400-normal.woff2` | Cormorant Garamond normal 400 | `cormorantgaramond/v21` | `D80DF8FF5AECD299A61549F9E29AB1ED0B9B05F4EA71D50FE978E07D5240B235` |
| `cormorant-garamond-500-normal.woff2` | Cormorant Garamond normal 500 | `cormorantgaramond/v21` | `D80DF8FF5AECD299A61549F9E29AB1ED0B9B05F4EA71D50FE978E07D5240B235` |
| `cormorant-garamond-600-normal.woff2` | Cormorant Garamond normal 600 | `cormorantgaramond/v21` | `D80DF8FF5AECD299A61549F9E29AB1ED0B9B05F4EA71D50FE978E07D5240B235` |
| `cormorant-garamond-700-normal.woff2` | Cormorant Garamond normal 700 | `cormorantgaramond/v21` | `D80DF8FF5AECD299A61549F9E29AB1ED0B9B05F4EA71D50FE978E07D5240B235` |
| `cormorant-garamond-400-italic.woff2` | Cormorant Garamond italic 400 | `cormorantgaramond/v21` | `E48E58027030DF56869B795CA6F19B7012158275F7AD7CDE1900B4A0B68D02E2` |

## License notices (verbatim from `google/fonts` main, 2026-12-27)

| File | Official source URL | Copyright | SHA-256 (UTF-8) | Upstream `source.commit` |
|---|---|---|---|---|
| `OFL-Cinzel.txt` | `https://raw.githubusercontent.com/google/fonts/main/ofl/cinzel/OFL.txt` | Copyright 2020 The Cinzel Project Authors (https://github.com/NDISCOVER/Cinzel) | `f2b3029aba64c378bf0963b62945eee15e564fe4330b934c8f2eb058282b5e83` | `8271e162a7c6064ff1e539ba86011b16b6a6184f` |
| `OFL-Cinzel-Decorative.txt` | `https://raw.githubusercontent.com/google/fonts/main/ofl/cinzeldecorative/OFL.txt` | Copyright (c) 2012 Natanael Gama (info@ndiscovered.com), with Reserved Font Name 'Cinzel' | `1e5d6660366ddcfca4f2fc10e2acfba9fa4d97d40aec80d7dbfd41d730a420ae` | `1c62abfb8d5e27ea0a09169d621b32d24fdb8691` |
| `OFL-Cormorant-Garamond.txt` | `https://raw.githubusercontent.com/google/fonts/main/ofl/cormorantgaramond/OFL.txt` | Copyright 2015 the Cormorant Project Authors (github.com/CatharsisFonts/Cormorant) | `60700d351cac4650c51f3f9db318d2a420f8b45052dba2715eb5fec41f0f6956` | `6d210fd3550b7358ca62d6ba3e354ec1ec940813` |

Upstream `METADATA.pb` files:
`https://raw.githubusercontent.com/google/fonts/main/ofl/{cinzel,cinzeldecorative,cormorantgaramond}/METADATA.pb` (all `license: "OFL"`).
