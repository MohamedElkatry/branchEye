# External benchmark data: sources, licences, checksums

The files themselves are git-ignored and docker-ignored; only this record is committed. Every number computed from
them is a **public benchmark, not client accuracy**. Plan: `docs/plans/FORECAST_COMPLETE.md`.

## sandwich/: Sandwich Analytics Part II

- **Title:** Sandwich Analytics Part II: Transaction and Weather Data for 10 Quickserve Sandwich Locations Over a One Year Period
- **Authors:** Trent Spaulding, Hayden X. Laws, Veronika W. Davenport, Edgar E. Hassler, Joseph A. Cazier (Appalachian State University)
- **Published:** Mendeley Data, version 2, 23 December 2020. DOI [10.17632/bfkvybtpj6.2](https://doi.org/10.17632/bfkvybtpj6.2)
- **Licence:** CC BY 4.0 (attribution required: cite as above)
- **Citation:** Spaulding, T., Laws, H. X., Davenport, V. W., Hassler, E. E., Cazier, J. A. (2020). *Sandwich Analytics Part II: Transaction and Weather Data for 10 Quickserve Sandwich Locations Over a One Year Period*. Mendeley Data, V2. doi:10.17632/bfkvybtpj6.2
- **Downloaded:** by Mohamed in a browser, 16 Dec 2026 (scripted download is blocked by a Cloudflare check). Placed here 16 Dec 2026.
- **Verified:** all 11 files match the sha256 published by the Mendeley public API (16 Dec 2026):

```
1b014b796efc4e854ed045a1d288ff1b379f9dedfae467fdc091294184eb8769 Ing_in_item.csv
ba2a5d663fa6e32ca49f619d4d1aedb945ccca82b1e737ad4bc80d6f38457837 Ingredient.csv
301d6044e26d119c7cf78e30995e2fb0bb72b49b0f4e6df60b52f9b063ddc7e4 Item_on_receipt.csv
c727a88ae67e163259872c26eacf4931cf5b0ff862a3b54f8a5327dfd1d34fef Menu_item.csv
706173a2eaa6cf47d7bf4ba3fc57c1fbd34d3e6754528a65aa4e30cd40ee6745 Payment.csv
3137193ddf7b42ac1086b4f2555944daa0baf84bd4163addd59f50fe4366179e Receipt.csv
11e5f84e646c6fd61629a9cba03d137d1095af875f7ff3331b1312b3d38909ff SA1_AppWichStoreAttributes.csv
3ab9f321bf9230dbea065a09404e8bf113b63ac5a4bdc3540d8cde22bd50688e SA1_county_crime.csv
50c6132ea40c20292661c24f3e6d17de42bda3dd9345c890b84b936629661718 SA1_county_demographic.csv
cefd7d945c09b19189117949bd19374e4e2a886b8df82e9c363fa084d46654ea SA1_county_employment.csv
f3ae32513c79e2560daaa191e9730651b8206cd6301cabd48974612bdd34dc5f hourly_weather.csv
```

## recruit/: Recruit Restaurant Visitor Forecasting

- **Source:** Kaggle competition [recruit-restaurant-visitor-forecasting](https://www.kaggle.com/competitions/recruit-restaurant-visitor-forecasting) (Recruit Holdings; AirREGI / Hot Pepper Gourmet data), 2017-2018
- **Licence:** the competition's rules, accepted by Mohamed on 16 Dec 2026. **Internal evaluation only:** never ship a model trained on it, never show its numbers to a client, never redistribute the files.
- **Downloaded:** by Mohamed, 16 Dec 2026; the per-file zips were unzipped here.
- **sha256 of the unzipped files:**

```
50c6ce5583e8938bf0f47cb9dca986a4916111c0921bcc5cfb04acf8fbbda0bc  air_reserve.csv
355af01df53ba67d70a2bb762b18e76095a78245495cc14a3de3886834dc1d33  air_store_info.csv
6bbf58c94337cd60e483da9a1a7b214bb8f10ad8e39354ec75922b8fb406ab07  air_visit_data.csv
67fe2fdec775bdc9a1545bcf14400af9d8631c258e36ef7f28e7c616ce0691e7  date_info.csv
ff0dbf85e798993eaef5c54433ffe154858e16b90817fdf3168f826c94cd0caf  hpg_reserve.csv
3f091797f1e37e20aba05dace2767e2fbc4b384ed2efec88c8358f2d31ef01e0  hpg_store_info.csv
b19415025e82d6630f029bc21cd49e9ecee5b775dc61a6292b2615fcf55a8e76  sample_submission.csv
5092ef7e83c98ed7300a79686ced75063e96e24f74eea2c267426c56aa341f33  store_id_relation.csv
```

## indonesia_fnb/: Anonymous Transactional Dataset (THE FINAL HOLDOUT: do not open)

- **Role:** the new, separately governed final holdout approved by Mohamed on 22 Dec 2026 (decision 3). Opened once,
  only by `eval/holdout_run.py` through the guard `eval/holdout.py`, for the engine key frozen in
  `eval/benchmarks/holdout_freeze.json`. Never used for development, tuning or debugging. Protocol:
  `docs/plans/NEW_HOLDOUT_PROPOSAL.md`.
- **Title:** Anonymous Transactional Dataset. **Authors:** Mychael Maoeretz Engel, Ford Lumban Gaol, Aditya Kurniawan,
  Widodo Budiharto (Bina Nusantara University; Universitas Ciputra Surabaya).
- **Published:** Mendeley Data, version 2, 21 January 2026. DOI [10.17632/kcgf45y24m.2](https://doi.org/10.17632/kcgf45y24m.2)
- **Licence:** CC BY 4.0 (checked on the Mendeley public API, 22 Dec 2026; attribution required: cite as above)
- **Content (documented):** POS transactions of one Indonesian food-and-beverage MSME with several outlets, January
  to September 2025, and product metadata.
- **Downloaded:** by Mohamed in a browser, 22 Dec 2026 23:36–23:37 (scripted download is blocked by a Cloudflare
  check). **Verified:** both files match the sha256 published by the Mendeley public API (22 Dec 2026), checked by
  `eval.holdout.verify_download` without reading a row:

```
36f2412969f8241e72b5f3eb395e5af13a7ba042de1e6ecdbe32bee23723ef90 Transactions.csv
09e3d91530797fb0c2c5a214f5660a6e2235521b1cf332382343c75e7708d047 Products.csv
```

## Not used

- Pakistan's Largest E-Commerce Dataset (Kaggle, zusmani): licence `copyright-authors` (all rights reserved). Skipped.
- `restaurant_sales_data.csv` and "Retail Transactions" files Mohamed downloaded by mistake: ignored, not placed here.
