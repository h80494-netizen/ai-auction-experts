#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
2021~2023 기존 특목고 진학률 파일 + 최근 3개년(2023~2025 티스토리) + 2026년 최신(리치고 전국 239개교)
연도별 가중치(2026:40%, 2025:30%, 2024:20%, 기존 21~23:10%) 통합 업데이트 스크립트.

기능:
  1) 원본 엑셀 안전 백업 (최초 1회만 *_backup_2021_2023.xlsx 생성)
  2) https://benjaminin.tistory.com/116 에서 2023·2024·2025 연도별 진학률 파싱
  3) 리치고(m.richgo.ai/realty/school-ranking/middle, 2026.03.01 기준) 전국 10%↑ 239개교(수도권 182 + 비수도권 57) 통합
  4) 연도별 가중치 적용 후 data/중학교학군/특목고진학률.xlsx, 중학교학군.xlsx, 명문중배정행정동.xlsx 갱신
  5) 2026 전국 10%↑ 전체 239개교 시트('2026전국10%이상') 함께 수록
"""
from __future__ import annotations

import os
import re
import shutil
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from bs4 import BeautifulSoup


BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(BACKEND_DIR, ".."))
SCHOOL_DIR = os.path.join(PROJECT_ROOT, "data", "중학교학군")
RATE_EXCEL = os.path.join(SCHOOL_DIR, "특목고진학률.xlsx")
DIST_EXCEL = os.path.join(SCHOOL_DIR, "중학교학군.xlsx")
DONG_EXCEL = os.path.join(SCHOOL_DIR, "명문중배정행정동.xlsx")

# 연도별 가중치: 최신 연도 비중 강화 (2026: 40%, 2025: 30%, 2024: 20%, 기존 2021~2023: 10%)
WEIGHT_2026 = 0.40
WEIGHT_2025 = 0.30
WEIGHT_2024 = 0.20
WEIGHT_BASE = 0.10

# 리치고(https://m.richgo.ai/realty/school-ranking/middle, 2026.03.01 기준)
# 전국 과고·외고·자사고 진학률 10.00% 이상 전체 239개교 (수도권 182 + 비수도권 57)
RICHGO_2026_TSV = """
서울	1	3	대원국제중학교	광진구 중곡동	61.96%	S010002151
서울	2	4	영훈국제중학교	강북구 미아동	61.59%	S010002279
서울	3	6	세화여자중학교	서초구 반포동	58.26%	S010000718
서울	4	8	신동중학교	서초구 잠원동	53.63%	S010000722
서울	5	9	양정중학교	양천구 목동	51.20%	S010000997
서울	6	10	압구정중학교	강남구 압구정동	48.31%	S010000702
서울	7	11	경원중학교	서초구 잠원동	46.47%	S010000700
서울	8	12	휘문중학교	강남구 대치동	45.63%	S010000736
서울	9	13	신사중학교	강남구 압구정동	43.93%	S010000724
서울	10	14	중동중학교	강남구 일원동	40.88%	S010000733
서울	11	16	신반포중학교	서초구 반포동	39.87%	S010000723
서울	12	17	경희중학교	동대문구 회기동	37.01%	S010001364
서울	13	18	신구중학교	강남구 신사동	36.17%	S010000721
서울	14	19	신일중학교	강북구 미아동	33.98%	S010002278
서울	15	20	보성중학교	송파구 방이동	33.62%	S010000870
서울	16	21	원촌중학교	서초구 반포동	33.24%	S010000730
서울	17	23	배재중학교	강동구 고덕동	31.41%	S010000869
서울	18	25	잠실중학교	송파구 신천동	29.38%	S010000888
서울	19	28	한영중학교	강동구 상일동	28.39%	S010000896
서울	20	29	단국대학교사범대학부속중학교	강남구 대치동	27.94%	S010000704
서울	21	30	길음중학교	성북구 길음동	27.50%	S010005595
서울	22	31	서일중학교	서초구 서초동	27.48%	S010000716
서울	23	33	경일중학교	성동구 성수동1가	27.27%	S010005212
서울	24	32	중앙중학교	종로구 계동	27.27%	S010002359
서울	25	35	대명중학교	강남구 대치동	26.89%	S010000705
서울	26	36	서울대학교사범대학부설중학교	성북구 종암동	26.49%	S000003514
서울	27	37	대신중학교	종로구 행촌동	25.56%	S010002339
서울	28	38	청운중학교	종로구 청운동	25.20%	S010002361
서울	29	39	고명중학교	성북구 돈암동	25.00%	S010002265
서울	30	43	성수중학교	성동구 성수동1가	23.73%	S010002155
서울	31	44	월촌중학교	양천구 목동	23.09%	S010001001
서울	32	46	광희중학교	성동구 응봉동	22.88%	S010002149
서울	33	47	대광중학교	동대문구 신설동	22.86%	S010001365
서울	34	48	삼각산중학교	강북구 미아동	22.73%	S010005180
서울	35	49	청량중학교	동대문구 청량리동	22.69%	S010001388
서울	36	50	목운중학교	양천구 목동	22.68%	S010005515
서울	37	51	광남중학교	광진구 광장동	22.61%	S010002145
서울	38	52	행당중학교	성동구 행당동	22.54%	S010002162
서울	39	54	동마중학교	성동구 마장동	22.43%	S010002152
서울	40	55	역삼중학교	강남구 역삼동	22.08%	S010000728
서울	41	56	양진중학교	광진구 광장동	21.95%	S010005286
서울	42	57	개운중학교	성북구 돈암동	21.92%	S010005271
서울	43	58	오륜중학교	송파구 방이동	21.71%	S010000884
서울	44	59	해누리중학교	송파구 가락동	21.54%	S010006434
서울	45	60	선덕중학교	도봉구 쌍문동	21.28%	S010001712
서울	46	61	대청중학교	강남구 대치동	20.98%	S010000707
서울	47	63	잠신중학교	송파구 잠실동	20.80%	S010000887
서울	48	64	구룡중학교	강남구 개포동	20.51%	S010000701
서울	49	65	동덕여자중학교	서초구 방배동	20.00%	S010000710
서울	50	66	옥정중학교	성동구 옥수동	19.89%	S010002158
서울	51	67	무학중학교	성동구 행당동	19.59%	S010002154
서울	52	69	상명중학교	노원구 중계동	19.35%	S010001710
서울	53	70	송파중학교	송파구 가락동	19.35%	S010000877
서울	54	71	명일중학교	강동구 고덕동	19.20%	S010000864
서울	55	74	용강중학교	용산구 이촌동	18.92%	S010002355
서울	56	75	보인중학교	송파구 오금동	18.83%	S010000871
서울	57	79	송례중학교	송파구 장지동	18.43%	S010006041
서울	58	80	동대문중학교	동대문구 전농동	18.42%	S010001368
서울	59	82	서문여자중학교	서초구 방배동	18.14%	S010000714
서울	60	83	개포중학교	강남구 개포동	18.06%	S010000699
서울	61	84	가원중학교	송파구 가락동	18.06%	S010000857
서울	62	85	대치중학교	강남구 도곡동	17.93%	S010000708
서울	63	87	노곡중학교	도봉구 창동	17.54%	S010001698
서울	64	88	고덕중학교	강동구 고덕동	17.51%	S010000860
서울	65	89	환일중학교	중구 만리동2가	17.50%	S010002364
서울	66	91	삼선중학교	성북구 동소문동1가	17.39%	S010002270
서울	67	92	한양대학교사범대학부속중학교	성동구 사근동	17.36%	S010002161
서울	68	93	불암중학교	노원구 하계동	17.26%	S010001706
서울	69	94	목일중학교	양천구 신정동	17.18%	S010000979
서울	70	97	신천중학교	송파구 잠실동	16.91%	S010000880
서울	71	98	동도중학교	마포구 염리동	16.90%	S010001929
서울	72	99	을지중학교	노원구 중계동	16.89%	S010005210
서울	73	100	서운중학교	서초구 서초동	16.85%	S010000715
서울	74	-	장위중학교	성북구 장위동	16.85%	S010002283
서울	75	-	남대문중학교	성북구 장위동	16.67%	S010002266
서울	76	-	대왕중학교	강남구 수서동	16.55%	S010000706
서울	77	-	전농중학교	동대문구 전농동	16.53%	S010001382
서울	78	-	솔샘중학교	강북구 미아동	16.44%	S010005516
서울	79	-	상명대학교사범대학부속여자중학교	종로구 홍지동	16.44%	S010002346
서울	80	-	중앙대학교사범대학부속중학교	동작구 흑석동	16.33%	S010001575
서울	81	-	언주중학교	강남구 삼성동	16.23%	S010000727
서울	82	-	선유중학교	영등포구 양평동3가	16.19%	S010001184
서울	83	-	청담중학교	강남구 청담동	16.13%	S010000735
서울	84	-	동명여자중학교	서대문구 천연동	16.00%	S010001930
서울	85	-	창동중학교	도봉구 방학동	15.94%	S010001726
서울	86	-	태랑중학교	노원구 공릉동	15.69%	S010001730
서울	87	-	서라벌중학교	강북구 우이동	15.60%	S010002271
서울	88	-	가락중학교	송파구 송파동	15.43%	S010000856
서울	89	-	자양중학교	광진구 자양동	15.31%	S010002160
서울	90	-	창덕여자중학교	중구 정동	15.25%	S010002360
서울	91	-	중평중학교	노원구 하계동	15.04%	S010001725
서울	92	-	목동중학교	양천구 신정동	15.00%	S010000978
서울	93	-	봉은중학교	강남구 삼성동	14.94%	S010000713
서울	94	-	휘경중학교	동대문구 휘경동	14.91%	S010001393
서울	95	-	광성중학교	마포구 신수동	14.88%	S010001925
서울	96	-	성신여자중학교	성북구 돈암동	14.72%	S010002274
서울	97	-	번동중학교	강북구 번동	14.67%	S010002268
서울	98	-	내곡중학교	서초구 신원동	14.66%	S010006334
서울	99	-	도곡중학교	강남구 도곡동	14.48%	S010000709
서울	100	-	광운중학교	노원구 월계동	14.44%	S010001697
서울	101	-	윤중중학교	영등포구 여의도동	14.40%	S010001195
서울	102	-	배화여자중학교	종로구 필운동	14.39%	S010002344
서울	103	-	서울대학교사범대학부설여자중학교	종로구 이화동	14.29%	S000003562
서울	104	-	창일중학교	도봉구 창동	14.12%	S010001728
서울	105	-	중계중학교	노원구 중계동	14.08%	S010001723
서울	106	-	신목중학교	양천구 목동	13.86%	S010000988
서울	107	-	아현중학교	마포구 아현동	13.81%	S010001945
서울	108	-	여의도중학교	영등포구 여의도동	13.76%	S010001186
서울	109	-	진선여자중학교	강남구 역삼동	13.69%	S010000734
서울	110	-	상현중학교	동작구 상도동	13.66%	S010001564
서울	111	-	서울여자중학교	마포구 염리동	13.40%	S010001935
서울	112	-	동양중학교	동작구 흑석동	13.33%	S010001556
서울	113	-	숭문중학교	마포구 대흥동	13.33%	S010001941
서울	114	-	방배중학교	서초구 반포동	13.29%	S010000712
서울	115	-	중앙여자중학교	서대문구 북아현동	13.04%	S010001960
서울	116	-	신서중학교	양천구 신정동	13.01%	S010000989
서울	117	-	동신중학교	강동구 천호동	12.75%	S010000862
서울	118	-	상일중학교	강동구 상일동	12.74%	S010000872
서울	119	-	당산서중학교	영등포구 당산동5가	12.66%	S010001172
서울	120	-	석촌중학교	송파구 가락동	12.63%	S010000873
서울	121	-	숭의여자중학교	동작구 대방동	12.58%	S010002352
서울	122	-	홍익대학교사범대학부속중학교	성북구 성북동	12.50%	S010002287
서울	123	-	숭곡중학교	성북구 하월곡동	12.38%	S010005612
서울	124	-	위례솔중학교	송파구 거여동	12.32%	S010005593
서울	125	-	강빛중학교	강동구 강일동	12.22%	S010006545
서울	126	-	문현중학교	송파구 장지동	12.20%	S010005520
서울	127	-	경신중학교	종로구 혜화동	12.12%	S010002336
서울	128	-	동국대학교사범대학부속중학교	동대문구 장안동	11.83%	S010001367
서울	129	-	성원중학교	성동구 성수동2가	11.76%	S010002156
서울	130	-	인창중학교	서대문구 충정로2가	11.71%	S010001956
서울	131	-	중원중학교	노원구 중계동	11.65%	S010001724
서울	132	-	종암중학교	성북구 종암동	11.64%	S010002284
서울	133	-	하계중학교	노원구 하계동	11.63%	S010001731
서울	134	-	수락중학교	노원구 상계동	11.51%	S010001713
서울	135	-	마장중학교	성동구 마장동	11.50%	S010005240
서울	136	-	신방학중학교	도봉구 방학동	11.48%	S010001715
서울	137	-	창문여자중학교	강북구 미아동	11.41%	S010002285
서울	138	-	전동중학교	동대문구 휘경동	11.21%	S010001383
서울	139	-	이화여자대학교사범대학부속이화금란중학교	서대문구 대신동	10.97%	S010001955
서울	140	-	성일중학교	동대문구 제기동	10.89%	S010001373
서울	141	-	덕성여자중학교	종로구 송현동	10.87%	S010002340
서울	142	-	풍성중학교	송파구 풍납동	10.81%	S010000893
서울	143	-	언북중학교	강남구 논현동	10.64%	S010000726
서울	144	-	세륜중학교	송파구 오금동	10.58%	S010000876
서울	145	-	강동중학교	강동구 강일동	10.31%	S010005540
서울	146	-	숙명여자중학교	강남구 도곡동	10.30%	S010000720
서울	147	-	상계중학교	노원구 상계동	10.13%	S010001709
서울	148	-	백운중학교	도봉구 쌍문동	10.00%	S010001704
서울	149	-	창북중학교	도봉구 창동	10.00%	S010001727
경기	1	1	청심국제중학교	가평군 설악면	86.11%	S090005419
경기	2	7	포천여자중학교	포천시 신북면	56.35%	S090004174
경기	3	40	과천문원중학교	과천시 별양동	24.67%	S090003014
경기	4	76	귀인중학교	안양시 동안구 평촌동	18.78%	S090003019
경기	5	86	과천중학교	과천시 중앙동	17.59%	S090003016
경기	6	-	율정중학교	양주시 옥정동	14.29%	S090006056
경기	7	-	대화중학교	고양시 일산서구 대화동	13.53%	S090000948
경기	8	-	문정중학교	용인시 수지구 풍덕천동	13.12%	S090003474
경기	9	-	대안여자중학교	안양시 동안구 호계동	13.09%	S090003021
경기	10	-	낙원중학교	성남시 분당구 판교동	12.83%	S090006422
경기	11	-	오마중학교	고양시 일산서구 주엽동	12.62%	S090000959
경기	12	-	덕은한강중학교	고양시 덕양구 덕은동	12.50%	S090007626
경기	13	-	용인신촌중학교	용인시 기흥구 보정동	11.82%	S090004972
경기	14	-	과천율목중학교	과천시 갈현동	11.54%	S090007679
경기	15	-	갈뫼중학교	의왕시 내손동	11.26%	S090001365
경기	16	-	용인한빛중학교	용인시 수지구 동천동	11.11%	S090005749
경기	17	-	백현중학교	성남시 분당구 정자동	10.96%	S090002180
경기	18	-	정발중학교	고양시 일산동구 마두동	10.65%	S090000965
경기	19	-	범계중학교	안양시 동안구 호계동	10.33%	S090003024
경기	20	-	보평중학교	성남시 분당구 백현동	10.31%	S090005698
인천	1	34	인천신정중학교	연수구 송도동	27.12%	S040002021
인천	2	45	인천예송중학교	연수구 송도동	23.05%	S040002054
인천	3	77	박문중학교	연수구 송도동	18.64%	S040000439
인천	4	-	인천중산중학교	영종구 중산동	15.86%	S040002284
인천	5	-	신송중학교	연수구 송도동	15.71%	S040001790
인천	6	-	인천해송중학교	연수구 송도동	14.88%	S040001973
인천	7	-	인천현송중학교	연수구 송도동	13.65%	S040002307
인천	8	-	능허대중학교	연수구 송도동	13.53%	S040001723
인천	9	-	인천공항중학교	영종구 운서동	12.94%	S040000436
인천	10	-	영종중학교	영종구 운남동	12.31%	S040000430
인천	11	-	인천청호중학교	서해구 청라동	12.03%	S040002336
인천	12	-	진산중학교	부평구 삼산동	10.71%	S040001806
인천	13	-	부원여자중학교	부평구 부평동	10.44%	S040000772
대전	1	27	대덕중학교	유성구 가정동	29.01%	S060000450
대전	2	42	대전대성중학교	중구 목동	24.07%	S060000248
대전	3	53	대전삼육중학교	서구 도마동	22.45%	S060000468
대전	4	68	대전어은중학교	유성구 어은동	19.42%	S060000472
대전	5	78	대전전민중학교	유성구 전민동	18.46%	S060000475
대전	6	95	대전탄방중학교	서구 둔산동	17.16%	S060000479
대전	7	96	대전문정중학교	서구 둔산동	16.98%	S060000461
대전	8	-	대전외삼중학교	유성구 반석동	16.54%	S060001064
대전	9	-	유성중학교	유성구 상대동	16.36%	S060000485
대전	10	-	대전노은중학교	유성구 노은동	15.93%	S060000455
대전	11	-	대전대신중학교	서구 복수동	15.69%	S060000456
대전	12	-	대전관평중학교	유성구 관평동	15.24%	S060001174
대전	13	-	대전삼천중학교	서구 둔산동	13.43%	S060000469
대전	14	-	대전동화중학교	유성구 관평동	13.00%	S060001117
대전	15	-	대전갑천중학교	서구 월평동	12.76%	S060000451
대전	16	-	대전원신흥중학교	유성구 원신흥동	12.50%	S060001375
대전	17	-	대전장대중학교	유성구 장대동	12.50%	S060001061
대전	18	-	대전도안중학교	서구 도안동	11.52%	S060001217
대전	19	-	대전지족중학교	유성구 지족동	11.22%	S060000477
대전	20	-	대전덕명중학교	유성구 덕명동	10.95%	S060001245
대전	21	-	대전글꽃중학교	중구 문화동	10.69%	S060001135
대전	22	-	대전태평중학교	중구 태평동	10.67%	S060000267
대전	23	-	대전자운중학교	유성구 신봉동	10.34%	S060001090
대전	24	-	대전봉명중학교	유성구 봉명동	10.09%	S060001180
대전	25	-	대전문지중학교	유성구 전민동	10.00%	S060000462
부산	1	5	부산국제중학교	부산진구 당감동	60.00%	S020000969
부산	2	15	브니엘예술중학교	금정구 구서동	40.85%	S020000780
부산	3	41	해운대중학교	해운대구 우동	24.49%	S020001644
부산	4	62	센텀중학교	해운대구 재송동	20.81%	S020001910
부산	5	72	해강중학교	해운대구 우동	19.15%	S020001893
부산	6	-	해운대여자중학교	해운대구 우동	15.08%	S020001643
부산	7	-	용호중학교	남구 용호동	13.04%	S020000623
부산	8	-	분포중학교	남구 용호동	12.55%	S020000616
부산	9	-	용수중학교	북구 화명동	10.96%	S020001227
부산	10	-	여명중학교	동래구 사직동	10.88%	S020000789
부산	11	-	양운중학교	해운대구 좌동	10.19%	S020001637
부산	12	-	삼성중학교	사하구 감천동	10.13%	S020001426
경남	1	-	반송여자중학교	창원시 성산구 반림동	16.52%	S160002360
경남	2	-	삼정자중학교	창원시 성산구 성주동	15.02%	S160003406
경남	3	-	웅남중학교	창원시 성산구 상남동	12.32%	S160002368
경남	4	-	반림중학교	창원시 성산구 반림동	12.24%	S160002359
경남	5	-	반송중학교	창원시 성산구 반림동	10.23%	S160002361
충남	1	24	탕정중학교	아산시 탕정면	30.79%	S120002670
충남	2	-	천안불당중학교	천안시 서북구 불당동	13.85%	S120002508
충남	3	-	천안불무중학교	천안시 서북구 불당동	12.84%	S120002891
전북	1	26	화산중학교	완주군 화산면	29.21%	S130001057
전북	2	73	영선중학교	고창군 무장면	19.05%	S130000477
전북	3	-	지평선중학교	김제시 성덕면	12.50%	S130002455
울산	1	-	옥동중학교	남구 옥동	15.35%	S070000141
울산	2	-	학성중학교	남구 신정동	10.80%	S070000151
전남광주	1	2	광양제철중학교	광양시 금호동	70.37%	S140000546
전남광주	2	-	용정중학교	보성군 미력면	16.67%	S140004883
경북	1	22	포항제철중학교	포항시 남구 지곡동	31.75%	S150003543
경북	2	90	김천중학교	김천시 부곡동	17.39%	S150001636
강원	1	81	원주삼육중학교	원주시 무실동	18.18%	S100001308
제주	1	-	한림여자중학교	제주시 한림읍	10.71%	S170000169
대구	1	-	학산중학교	달서구 월성동	10.32%	S030000402
""".strip()

SIDO_FULL_MAP = {
    "서울": "서울특별시",
    "경기": "경기도",
    "인천": "인천광역시",
    "대전": "대전광역시",
    "부산": "부산광역시",
    "경남": "경상남도",
    "충남": "충청남도",
    "전북": "전북특별자치도",
    "울산": "울산광역시",
    "전남광주": "전라남도",
    "경북": "경상북도",
    "강원": "강원특별자치도",
    "제주": "제주특별자치도",
    "대구": "대구광역시",
}


def _norm_sido(text: str) -> str:
    s = str(text or "").strip()
    for p in ("서울", "경기", "인천", "부산", "대구", "대전", "광주", "울산", "세종", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"):
        if s.startswith(p) or f" {p}" in s:
            return p
    return ""


def _norm_school_key(name: str) -> str:
    s = re.sub(r"[\s·?]+", "", str(name or "").strip())
    s = re.sub(r"^(서울|인천|경기)", "", s)
    return s


def _parse_pct(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().replace("%", "").replace(",", "")
    if not s or s == "-" or s.lower() == "nan":
        return None
    try:
        f = float(s)
        if f <= 1.0 and "%" not in str(val):
            return round(f * 100.0, 2)
        return round(f, 2)
    except Exception:
        return None


def fetch_tistory_3yr_rates() -> Dict[Tuple[str, str], Dict[str, Any]]:
    """https://benjaminin.tistory.com/116 에서 2023·2024·2025 연도별 특목고 진학률(%) 파싱"""
    out: Dict[Tuple[str, str], Dict[str, Any]] = {}
    try:
        req = urllib.request.Request(
            "https://benjaminin.tistory.com/116",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/126.0.0.0"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        soup = BeautifulSoup(html, "html.parser")
        for tb in soup.find_all("table"):
            h2 = tb.find_previous("h2")
            h2_txt = h2.get_text(" ", strip=True) if h2 else ""
            # 기존 엑셀(과고+외고/국제고+자사고) 및 리치고(과고·외고·자사고)와 동일 지표인
            # '■ 4. 과학고+외고+자사(명문 종합)' 섹션 테이블만 정확히 사용 (지표 혼선 방지!)
            if "과학고+외고+자사" not in h2_txt and "명문 종합" not in h2_txt:
                continue
            rows = tb.find_all("tr")
            if len(rows) < 2:
                continue
            ths = [td.get_text(" ", strip=True) for td in rows[0].find_all(["th", "td"])]
            if len(ths) < 6 or ths[1] != "중학교":
                continue
            for tr in rows[1:]:
                vals = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
                if len(vals) < 6:
                    continue
                nm = vals[1].strip()
                reg = vals[2].strip()
                sido = _norm_sido(reg)
                # 퍼센트 행(2023, 2024, 2025가 %로 표기된 표)만 사용
                if "%" in vals[3] or "%" in vals[4] or "%" in vals[5]:
                    r23 = _parse_pct(vals[3])
                    r24 = _parse_pct(vals[4])
                    r25 = _parse_pct(vals[5])
                    k = (sido, _norm_school_key(nm))
                    prev = out.get(k) or {"name": nm, "sido": sido, "region": reg, "r2023": None, "r2024": None, "r2025": None}
                    if r23 is not None:
                        prev["r2023"] = r23
                    if r24 is not None:
                        prev["r2024"] = r24
                    if r25 is not None:
                        prev["r2025"] = r25
                    out[k] = prev
                elif len(vals) >= 8 and "%" in vals[7]:
                    # 진학자수 표에서도 2025 진학률 보완
                    r25 = _parse_pct(vals[7])
                    k = (sido, _norm_school_key(nm))
                    prev = out.get(k) or {"name": nm, "sido": sido, "region": reg, "r2023": None, "r2024": None, "r2025": None}
                    if prev["r2025"] is None and r25 is not None:
                        prev["r2025"] = r25
                    out[k] = prev
        print(f"[Tistory 2023-2025] Parsed {len(out)} unique schools (metro={sum(1 for k in out if k[0] in ('서울','경기','인천'))})")
    except Exception as e:
        print(f"[Tistory warning] Failed to fetch live tistory data: {e}")
    return out


def parse_richgo_2026() -> Tuple[List[Dict[str, Any]], Dict[Tuple[str, str], Dict[str, Any]]]:
    rows: List[Dict[str, Any]] = []
    by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for line in RICHGO_2026_TSV.splitlines():
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 7:
            continue
        sido, sido_rank, nat_rank, nm, sigungu_dong, rate_str, code = parts[:7]
        r26 = _parse_pct(rate_str)
        rec = {
            "sido": sido,
            "sido_rank": int(sido_rank) if sido_rank.isdigit() else 0,
            "nat_rank": nat_rank,
            "name": nm,
            "sigungu_dong": sigungu_dong,
            "full_addr": f"{SIDO_FULL_MAP.get(sido, sido)} {sigungu_dong}".strip(),
            "r2026": r26,
            "school_code": code,
        }
        rows.append(rec)
        by_key[(sido, _norm_school_key(nm))] = rec
    print(f"[Richgo 2026] Loaded {len(rows)} nationwide >=10% schools (metro={sum(1 for r in rows if r['sido'] in ('서울','경기','인천'))})")
    return rows, by_key


def compute_weighted_rate(
    r_base: Optional[float],
    r2024: Optional[float],
    r2025: Optional[float],
    r2026: Optional[float],
) -> Tuple[float, str]:
    """
    연도별 가중치(2026: 40%, 2025: 30%, 2024: 20%, 기존 21~23: 10%) 적용.
    가용 연도 가중치 합으로 자동 정규화하여 산출한다.
    """
    num = 0.0
    den = 0.0
    tags = []
    if r_base is not None:
        num += r_base * WEIGHT_BASE
        den += WEIGHT_BASE
        tags.append("기존(21~23)")
    if r2024 is not None:
        num += r2024 * WEIGHT_2024
        den += WEIGHT_2024
        tags.append("24년")
    if r2025 is not None:
        num += r2025 * WEIGHT_2025
        den += WEIGHT_2025
        tags.append("25년")
    if r2026 is not None:
        num += r2026 * WEIGHT_2026
        den += WEIGHT_2026
        tags.append("26년(리치고)")
    if den <= 0:
        return 0.0, ""
    return round(num / den, 2), "+".join(tags)


def load_existing_baseline_rows(excel_path: str) -> List[Dict[str, Any]]:
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    ws = wb["특목고학군"]
    rows_raw = list(ws.iter_rows(values_only=True))
    if len(rows_raw) < 3:
        return []
    headers = [str(h or "").strip() for h in rows_raw[1]]
    idx_map = {h: i for i, h in enumerate(headers)}

    def _get(row, col, default=None):
        ci = idx_map.get(col)
        return row[ci] if (ci is not None and ci < len(row)) else default

    out = []
    for row in rows_raw[2:]:
        nm = str(_get(row, "학교명") or "").strip()
        if not nm or nm == "None":
            continue
        addr = str(_get(row, "주소") or "").strip()
        addr1 = str(_get(row, "주소1") or "").strip()
        # 백업이 이미 가중 업데이트된 파일이면 기존(21~23) 컬럼 우선 사용
        base_pct = _parse_pct(_get(row, "기존(21~23)")) if "기존(21~23)" in idx_map else _parse_pct(_get(row, "비율"))
        sido = _norm_sido(addr) or _norm_sido(addr1) or _norm_sido(nm)
        out.append({
            "name": nm,
            "sido": sido,
            "addr": addr if addr != "None" else "",
            "sci": _get(row, "과고"),
            "fl": _get(row, "외고/국제고"),
            "jasago": _get(row, "자사고"),
            "gifted": _get(row, "기타영재고"),
            "total_students": _get(row, "총인원"),
            "special_total": _get(row, "특목총계"),
            "r_base": base_pct,
            "addr1": addr1 if addr1 != "None" else "",
            "region": str(_get(row, "지역") or "").strip(),
            "region1": str(_get(row, "지역1") or "").strip(),
        })
    return out


def update_workbook_sheet(
    excel_path: str,
    metro_rows: List[Dict[str, Any]],
    national_2026_rows: List[Dict[str, Any]],
    make_backup: bool = True,
) -> None:
    if make_backup:
        bak_path = excel_path.replace(".xlsx", "_backup_2021_2023.xlsx")
        if not os.path.exists(bak_path):
            shutil.copy2(excel_path, bak_path)
            print(f"[Backup] Created original backup: {os.path.basename(bak_path)}")

    wb = openpyxl.load_workbook(excel_path)
    # 1) 특목고학군 시트 갱신 (기존 시트 순서 보존)
    sheet_idx = wb.sheetnames.index("특목고학군") if "특목고학군" in wb.sheetnames else len(wb.sheetnames)
    if "특목고학군" in wb.sheetnames:
        del wb["특목고학군"]
    ws = wb.create_sheet(title="특목고학군", index=sheet_idx)

    now_lbl = datetime.now().strftime("%Y-%m-%d")
    ws.append([f"2021~2026년 연도별 가중치 적용 (26년 40% · 25년 30% · 24년 20% · 기존21~23년 10% | 갱신: {now_lbl})"])
    headers = [
        "학교명", "주소", "과고", "외고/국제고", "자사고", "기타영재고", "총인원", "특목총계",
        "비율", "기존(21~23)", "2024년", "2025년", "2026년(리치고)", "가중진학률(%)", "반영데이터",
        "주소1", "지역", "지역1",
    ]
    ws.append(headers)

    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    hdr_font = Font(bold=True, color="FFFFFF", size=10)
    for col_i in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=col_i)
        c.fill = hdr_fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center", vertical="center")

    hi30 = PatternFill("solid", fgColor="F3E8FF")
    hi20 = PatternFill("solid", fgColor="DBEAFE")
    hi10 = PatternFill("solid", fgColor="E0F2FE")

    for r in metro_rows:
        wpct = r["weighted_pct"]
        row_vals = [
            r["name"],
            r["addr"],
            r.get("sci"),
            r.get("fl"),
            r.get("jasago"),
            r.get("gifted"),
            r.get("total_students"),
            r.get("special_total"),
            round(wpct / 100.0, 6),  # build_elite_middle_school_districts.py가 읽는 핵심 컬럼('비율')
            f"{r['r_base']:.2f}%" if r["r_base"] is not None else "",
            f"{r['r2024']:.2f}%" if r["r2024"] is not None else "",
            f"{r['r2025']:.2f}%" if r["r2025"] is not None else "",
            f"{r['r2026']:.2f}%" if r["r2026"] is not None else "",
            wpct,
            r["source_tags"],
            r.get("addr1") or r["addr"],
            r.get("region") or "",
            r.get("region1") or "",
        ]
        ws.append(row_vals)
        cur_row = ws.max_row
        ws.cell(row=cur_row, column=9).number_format = "0.00%"
        fill = hi30 if wpct >= 30.0 else (hi20 if wpct >= 20.0 else (hi10 if wpct >= 10.0 else None))
        if fill:
            for ci in (1, 9, 14):
                ws.cell(row=cur_row, column=ci).fill = fill

    # 2) 2026전국10%이상 시트 (전국 239개교 참고용)
    if "2026전국10%이상" in wb.sheetnames:
        del wb["2026전국10%이상"]
    ws2 = wb.create_sheet(title="2026전국10%이상")
    ws2.append(["2026년 전국 중학교 특목고·자사고 진학률 10% 이상 (리치고 2026.03.01 기준 · 총 239개교)"])
    ws2.append(["시도", "시도순위", "전국순위(Top100)", "학교명", "시군구·동", "2026 진학률(%)", "학교코드"])
    for ci in range(1, 8):
        c = ws2.cell(row=2, column=ci)
        c.fill = PatternFill("solid", fgColor="0F766E")
        c.font = hdr_font
        c.alignment = Alignment(horizontal="center")
    for nr in national_2026_rows:
        ws2.append([nr["sido"], nr["sido_rank"], nr["nat_rank"], nr["name"], nr["sigungu_dong"], nr["r2026"], nr["school_code"]])

    wb.save(excel_path)
    print(f"[Saved Excel] {excel_path} (수도권 {len(metro_rows)}개교, 2026전국10%↑ {len(national_2026_rows)}개교)")


def main() -> None:
    # 1) 원본 백업이 이미 있으면 원본 백업에서 기존 21~23 데이터를 읽어 멱등성 보장
    bak_rate = RATE_EXCEL.replace(".xlsx", "_backup_2021_2023.xlsx")
    src_base_excel = bak_rate if os.path.exists(bak_rate) else RATE_EXCEL
    existing_rows = load_existing_baseline_rows(src_base_excel)
    print(f"[Baseline 2021-2023] Loaded {len(existing_rows)} schools from {os.path.basename(src_base_excel)}")

    tistory_map = fetch_tistory_3yr_rates()
    richgo_all, richgo_map = parse_richgo_2026()

    merged_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    old_10_cnt = 0

    for row in existing_rows:
        sido = row["sido"] or "서울"
        nk = _norm_school_key(row["name"])
        k = (sido, nk)
        if row["r_base"] is not None and row["r_base"] >= 10.0:
            old_10_cnt += 1

        t_info = tistory_map.get(k)
        r_info = richgo_map.get(k)
        # 기존 주소에 시도가 비어 있던 경우(예: '기타') 학교명만으로 수도권 후보 재매칭
        if not r_info:
            for msido in ("서울", "경기", "인천"):
                if (msido, nk) in richgo_map:
                    r_info = richgo_map[(msido, nk)]
                    sido = msido
                    k = (sido, nk)
                    break
        if not t_info:
            for msido in ("서울", "경기", "인천"):
                if (msido, nk) in tistory_map:
                    t_info = tistory_map[(msido, nk)]
                    break

        r_base = row["r_base"]
        if r_base is None and t_info and t_info.get("r2023") is not None:
            r_base = t_info["r2023"]
        r2024 = t_info.get("r2024") if t_info else None
        r2025 = t_info.get("r2025") if t_info else None
        r2026 = r_info.get("r2026") if r_info else None

        # 기존 21~23엔 10%↑였는데 2026 리치고 10%↑에 없고 티스토리 24·25에도 없는 경우:
        # 기존 수치만 남으면 구데이터가 과대반영되므로 2026 미진입 보수 추정치를 적용하지 않고 기존치 유지하되
        # 2024/2025 급락 데이터가 있으면 가중평균으로 정확히 하향 반영!
        wpct, tags = compute_weighted_rate(r_base, r2024, r2025, r2026)

        addr_best = row["addr"]
        if (not addr_best or addr_best == "기타") and r_info:
            addr_best = r_info["full_addr"]

        merged_by_key[k] = {
            **row,
            "sido": sido,
            "addr": addr_best,
            "r_base": r_base,
            "r2024": r2024,
            "r2025": r2025,
            "r2026": r2026,
            "weighted_pct": wpct,
            "source_tags": tags,
        }

    # 2) 리치고 2026 수도권 10%↑ 중 기존 엑셀에 없던 신규 학교 자동 편입
    newly_added = []
    for r in richgo_all:
        if r["sido"] not in ("서울", "경기", "인천"):
            continue
        k = (r["sido"], _norm_school_key(r["name"]))
        if k in merged_by_key:
            continue
        t_info = tistory_map.get(k)
        r_base = t_info.get("r2023") if t_info else None
        r2024 = t_info.get("r2024") if t_info else None
        r2025 = t_info.get("r2025") if t_info else None
        r2026 = r["r2026"]
        wpct, tags = compute_weighted_rate(r_base, r2024, r2025, r2026)
        dong_tok = r["sigungu_dong"].split()[-1] if r["sigungu_dong"] else ""
        merged_by_key[k] = {
            "name": r["name"],
            "sido": r["sido"],
            "addr": r["full_addr"],
            "sci": None, "fl": None, "jasago": None, "gifted": None,
            "total_students": None, "special_total": None,
            "r_base": r_base,
            "r2024": r2024,
            "r2025": r2025,
            "r2026": r2026,
            "weighted_pct": wpct,
            "source_tags": tags,
            "addr1": r["full_addr"],
            "region": dong_tok,
            "region1": dong_tok.replace("동", "").replace("읍", "").replace("면", ""),
        }
        newly_added.append((r["sido"], r["name"], wpct))

    # 3) 티스토리 2023~2025 수도권 급등 학교 중 가중진학률 10%↑이나 기존/리치고 누락 학교도 보완
    for k, t_info in tistory_map.items():
        if k[0] not in ("서울", "경기", "인천") or k in merged_by_key:
            continue
        wpct, tags = compute_weighted_rate(t_info.get("r2023"), t_info.get("r2024"), t_info.get("r2025"), None)
        if wpct >= 10.0:
            merged_by_key[k] = {
                "name": t_info["name"],
                "sido": k[0],
                "addr": f"{SIDO_FULL_MAP.get(k[0], k[0])} {t_info['region'].replace(k[0], '').strip()}".strip(),
                "sci": None, "fl": None, "jasago": None, "gifted": None,
                "total_students": None, "special_total": None,
                "r_base": t_info.get("r2023"),
                "r2024": t_info.get("r2024"),
                "r2025": t_info.get("r2025"),
                "r2026": None,
                "weighted_pct": wpct,
                "source_tags": tags,
                "addr1": "",
                "region": t_info["region"],
                "region1": "",
            }
            newly_added.append((k[0], t_info["name"], wpct))

    metro_sorted = sorted(merged_by_key.values(), key=lambda x: (-x["weighted_pct"], x["name"]))
    ge30 = sum(1 for x in metro_sorted if x["weighted_pct"] >= 30.0)
    ge20 = sum(1 for x in metro_sorted if 20.0 <= x["weighted_pct"] < 30.0)
    ge10 = sum(1 for x in metro_sorted if 10.0 <= x["weighted_pct"] < 20.0)
    tot10 = ge30 + ge20 + ge10
    dropped = [x for x in metro_sorted if x["r_base"] is not None and x["r_base"] >= 10.0 and x["weighted_pct"] < 10.0]

    print(f"\n[Weighted Result Summary]")
    print(f"  기존(21~23) 10%↑ 수도권 학교수: {old_10_cnt}개교")
    print(f"  신규 편입 수도권 학교수: {len(newly_added)}개교 (예: {newly_added[:8]})")
    print(f"  최근 급락 제외(<10%) 학교수: {len(dropped)}개교 (예: {[(x['name'], x['r_base'], x['weighted_pct']) for x in dropped[:8]]})")
    print(f"  최종 가중 10%↑ 수도권 학교수: {tot10}개교 (30%↑: {ge30}, 20~30%: {ge20}, 10~20%: {ge10})")

    for excel_p in (RATE_EXCEL, DIST_EXCEL, DONG_EXCEL):
        if os.path.exists(excel_p):
            update_workbook_sheet(excel_p, metro_sorted, richgo_all, make_backup=True)


if __name__ == "__main__":
    main()
