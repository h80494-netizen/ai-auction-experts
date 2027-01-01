# -*- coding: utf-8 -*-
"""
소상공인 상권 10대 대분류 및 세부업종 동적 지표 레지스트리 (Dynamic Config Registry)
- small_business.db 의 (cat_large_name, cat_medium_name, cat_small_name, name) 실데이터를
  표준 세부업종으로 정규화 분류하고,
- 업종별 기준 월 카드매출, 월 결제건수, 카드결제 비중(card_share),
  결제건당 방문·출석·내방 환산계수(visitors_per_tx)를 통해
  [업소당 하루 평균 방문자 수 (명/일)]를 일관되게 산출합니다.
"""

from typing import Dict, List, Any, Tuple


# 세부업종별 동적 단위경제 설정 레지스트리
# sales_man: 점포당 월평균 카드매출(만원)
# tx_cnt: 점포당 월평균 카드결제 건수(건)
# card_share: 전체 거래 중 카드결제 비중 (0~1)
# visitors_per_tx: 결제 1건당 실방문객 환산 계수 (동반인원 또는 정기권 다회 출석/내방상담 반영)
SUBCATEGORY_CONFIG_REGISTRY: Dict[str, Dict[str, Any]] = {
    # ==================== 1. 음식 ====================
    "한식 · 백반 · 국탕류": {
        "large": "음식", "icon": "fa-bowl-rice",
        "sales_man": 2350, "tx_cnt": 810, "card_share": 0.92, "visitors_per_tx": 2.05
    },
    "구이 · 고기 · 해산물": {
        "large": "음식", "icon": "fa-fire-burner",
        "sales_man": 3400, "tx_cnt": 520, "card_share": 0.93, "visitors_per_tx": 2.85
    },
    "카페 · 커피 · 음료": {
        "large": "음식", "icon": "fa-mug-hot",
        "sales_man": 1620, "tx_cnt": 2350, "card_share": 0.94, "visitors_per_tx": 1.22
    },
    "분식 · 김밥 · 샌드위치": {
        "large": "음식", "icon": "fa-utensils",
        "sales_man": 1720, "tx_cnt": 1420, "card_share": 0.92, "visitors_per_tx": 1.35
    },
    "베이커리 · 디저트 · 떡": {
        "large": "음식", "icon": "fa-bread-slice",
        "sales_man": 1950, "tx_cnt": 1520, "card_share": 0.93, "visitors_per_tx": 1.20
    },
    "치킨 · 피자 · 패스트푸드": {
        "large": "음식", "icon": "fa-burger",
        "sales_man": 2150, "tx_cnt": 1080, "card_share": 0.94, "visitors_per_tx": 1.45
    },
    "요리주점 · 호프 · 포차": {
        "large": "음식", "icon": "fa-beer-mug-empty",
        "sales_man": 2250, "tx_cnt": 450, "card_share": 0.93, "visitors_per_tx": 2.75
    },
    "일식 · 초밥 · 돈가스": {
        "large": "음식", "icon": "fa-fish",
        "sales_man": 2950, "tx_cnt": 780, "card_share": 0.94, "visitors_per_tx": 1.95
    },
    "양식 · 브런치 · 파스타": {
        "large": "음식", "icon": "fa-wine-glass",
        "sales_man": 2750, "tx_cnt": 720, "card_share": 0.94, "visitors_per_tx": 2.15
    },
    "중식 · 마라 · 아시안": {
        "large": "음식", "icon": "fa-bowl-food",
        "sales_man": 2450, "tx_cnt": 890, "card_share": 0.93, "visitors_per_tx": 1.85
    },
    "구내식당 · 뷔페": {
        "large": "음식", "icon": "fa-plate-wheat",
        "sales_man": 3800, "tx_cnt": 1650, "card_share": 0.88, "visitors_per_tx": 1.75
    },

    # ==================== 2. 소매 ====================
    "편의점": {
        "large": "소매", "icon": "fa-store",
        "sales_man": 4150, "tx_cnt": 6700, "card_share": 0.90, "visitors_per_tx": 1.08
    },
    "슈퍼마켓 · 식자재마트": {
        "large": "소매", "icon": "fa-cart-shopping",
        "sales_man": 4800, "tx_cnt": 2650, "card_share": 0.89, "visitors_per_tx": 1.20
    },
    "약국 · 의료기기": {
        "large": "소매", "icon": "fa-pills",
        "sales_man": 3650, "tx_cnt": 2100, "card_share": 0.88, "visitors_per_tx": 1.06
    },
    "화장품 · 뷰티스토어": {
        "large": "소매", "icon": "fa-spray-can-sparkles",
        "sales_man": 2300, "tx_cnt": 920, "card_share": 0.93, "visitors_per_tx": 1.25
    },
    "의류 · 패션 · 신발 · 잡화": {
        "large": "소매", "icon": "fa-shirt",
        "sales_man": 1680, "tx_cnt": 310, "card_share": 0.90, "visitors_per_tx": 1.65
    },
    "청과 · 정육 · 반찬 · 식료품": {
        "large": "소매", "icon": "fa-apple-whole",
        "sales_man": 2150, "tx_cnt": 940, "card_share": 0.82, "visitors_per_tx": 1.15
    },
    "휴대폰 · 가전 · 컴퓨터": {
        "large": "소매", "icon": "fa-mobile-screen-button",
        "sales_man": 2650, "tx_cnt": 240, "card_share": 0.85, "visitors_per_tx": 1.75
    },
    "문구 · 서점 · 스포츠 · 완구": {
        "large": "소매", "icon": "fa-book-open",
        "sales_man": 1580, "tx_cnt": 860, "card_share": 0.90, "visitors_per_tx": 1.30
    },
    "꽃집 · 화원 · 기프트샵": {
        "large": "소매", "icon": "fa-seedling",
        "sales_man": 1180, "tx_cnt": 290, "card_share": 0.86, "visitors_per_tx": 1.25
    },
    "생활용품 · 철물 · 주유/기타소매": {
        "large": "소매", "icon": "fa-boxes-stacked",
        "sales_man": 1950, "tx_cnt": 540, "card_share": 0.86, "visitors_per_tx": 1.18
    },

    # ==================== 3. 과학·기술 ====================
    "변호사 · 법무사 · 노무 · 특허": {
        "large": "과학·기술", "icon": "fa-scale-balanced",
        "sales_man": 2900, "tx_cnt": 85, "card_share": 0.45, "visitors_per_tx": 1.45
    },
    "세무사 · 공인회계사": {
        "large": "과학·기술", "icon": "fa-calculator",
        "sales_man": 2450, "tx_cnt": 110, "card_share": 0.45, "visitors_per_tx": 1.15
    },
    "경영 · 창업 · 비즈니스 컨설팅": {
        "large": "과학·기술", "icon": "fa-briefcase",
        "sales_man": 2350, "tx_cnt": 90, "card_share": 0.48, "visitors_per_tx": 1.15
    },
    "건축설계 · 토목 · 엔지니어링": {
        "large": "과학·기술", "icon": "fa-compass-drafting",
        "sales_man": 2750, "tx_cnt": 78, "card_share": 0.42, "visitors_per_tx": 1.10
    },
    "인테리어 · 시각 · 제품 디자인": {
        "large": "과학·기술", "icon": "fa-pen-ruler",
        "sales_man": 2150, "tx_cnt": 95, "card_share": 0.55, "visitors_per_tx": 1.25
    },
    "광고대행 · 마케팅 · 인쇄제작": {
        "large": "과학·기술", "icon": "fa-bullhorn",
        "sales_man": 2250, "tx_cnt": 125, "card_share": 0.58, "visitors_per_tx": 1.10
    },
    "사진관 · 스튜디오 촬영": {
        "large": "과학·기술", "icon": "fa-camera-retro",
        "sales_man": 1380, "tx_cnt": 295, "card_share": 0.92, "visitors_per_tx": 1.65
    },
    "번역 · 지식재산 · 전문과학 기타": {
        "large": "과학·기술", "icon": "fa-microscope",
        "sales_man": 1850, "tx_cnt": 92, "card_share": 0.55, "visitors_per_tx": 1.15
    },

    # ==================== 4. 예술·스포츠 ====================
    "헬스장 · 피트니스 · PT": {
        "large": "예술·스포츠", "icon": "fa-dumbbell",
        "sales_man": 2650, "tx_cnt": 165, "card_share": 0.90, "visitors_per_tx": 13.20
    },
    "골프연습장 · 스크린골프": {
        "large": "예술·스포츠", "icon": "fa-golf-ball-tee",
        "sales_man": 2450, "tx_cnt": 480, "card_share": 0.90, "visitors_per_tx": 2.20
    },
    "당구장 · 볼링 · 테니스 · 구기": {
        "large": "예술·스포츠", "icon": "fa-bowling-ball",
        "sales_man": 1480, "tx_cnt": 540, "card_share": 0.88, "visitors_per_tx": 2.35
    },
    "독서실 · 스터디카페": {
        "large": "예술·스포츠", "icon": "fa-book-open-reader",
        "sales_man": 1350, "tx_cnt": 420, "card_share": 0.94, "visitors_per_tx": 3.60
    },
    "노래연습장 · 코인노래방": {
        "large": "예술·스포츠", "icon": "fa-microphone-lines",
        "sales_man": 1280, "tx_cnt": 630, "card_share": 0.86, "visitors_per_tx": 2.30
    },
    "PC방 · 게임장 · 복합오락": {
        "large": "예술·스포츠", "icon": "fa-gamepad",
        "sales_man": 2100, "tx_cnt": 2150, "card_share": 0.91, "visitors_per_tx": 1.15
    },
    "복권 · 로또 판매점": {
        "large": "예술·스포츠", "icon": "fa-ticket",
        "sales_man": 2800, "tx_cnt": 2900, "card_share": 0.45, "visitors_per_tx": 1.02
    },

    # ==================== 5. 부동산 ====================
    "공인중개사사무소 (주거·상가)": {
        "large": "부동산", "icon": "fa-house-chimney-user",
        "sales_man": 920, "tx_cnt": 45, "card_share": 0.35, "visitors_per_tx": 1.80
    },
    "부동산 중개법인 · 상업용중개": {
        "large": "부동산", "icon": "fa-building-circle-check",
        "sales_man": 2350, "tx_cnt": 68, "card_share": 0.38, "visitors_per_tx": 1.75
    },
    "부동산 컨설팅 · 경매 · 투자자문": {
        "large": "부동산", "icon": "fa-chart-line",
        "sales_man": 1950, "tx_cnt": 56, "card_share": 0.42, "visitors_per_tx": 1.65
    },
    "부동산 임대 · 자산관리 · 분양": {
        "large": "부동산", "icon": "fa-key",
        "sales_man": 2450, "tx_cnt": 74, "card_share": 0.40, "visitors_per_tx": 1.35
    },

    # ==================== 6. 숙박 ====================
    "호텔 · 비즈니스호텔 · 리조트": {
        "large": "숙박", "icon": "fa-hotel",
        "sales_man": 6800, "tx_cnt": 620, "card_share": 0.85, "visitors_per_tx": 1.85
    },
    "모텔 · 일반숙박업": {
        "large": "숙박", "icon": "fa-bed",
        "sales_man": 2900, "tx_cnt": 580, "card_share": 0.82, "visitors_per_tx": 1.90
    },
    "고시원 · 원룸텔 · 레지던스": {
        "large": "숙박", "icon": "fa-building-user",
        "sales_man": 1420, "tx_cnt": 36, "card_share": 0.65, "visitors_per_tx": 14.50
    },
    "펜션 · 게스트하우스 · 민박": {
        "large": "숙박", "icon": "fa-campground",
        "sales_man": 1850, "tx_cnt": 165, "card_share": 0.84, "visitors_per_tx": 2.45
    },

    # ==================== 7. 시설관리·임대 ====================
    "건물청소 · 방역 · 소독 서비스": {
        "large": "시설관리·임대", "icon": "fa-broom",
        "sales_man": 1750, "tx_cnt": 92, "card_share": 0.55, "visitors_per_tx": 0.95
    },
    "인력공급 · 채용 · 고용알선": {
        "large": "시설관리·임대", "icon": "fa-people-group",
        "sales_man": 2150, "tx_cnt": 88, "card_share": 0.45, "visitors_per_tx": 1.55
    },
    "여행사 · 항공/투어 예약": {
        "large": "시설관리·임대", "icon": "fa-plane-departure",
        "sales_man": 2650, "tx_cnt": 115, "card_share": 0.78, "visitors_per_tx": 1.65
    },
    "전시 · 행사대행 · 사무지원": {
        "large": "시설관리·임대", "icon": "fa-clipboard-check",
        "sales_man": 1950, "tx_cnt": 140, "card_share": 0.68, "visitors_per_tx": 1.15
    },
    "빌딩 · 사업시설 유지관리 · 조경": {
        "large": "시설관리·임대", "icon": "fa-screwdriver-wrench",
        "sales_man": 2350, "tx_cnt": 82, "card_share": 0.48, "visitors_per_tx": 1.05
    },
    "렌터카 · 운송장비 대여": {
        "large": "시설관리·임대", "icon": "fa-car-side",
        "sales_man": 2850, "tx_cnt": 210, "card_share": 0.90, "visitors_per_tx": 1.45
    },
    "생활 · 레저 · 산업장비 렌탈": {
        "large": "시설관리·임대", "icon": "fa-toolbox",
        "sales_man": 1680, "tx_cnt": 175, "card_share": 0.82, "visitors_per_tx": 1.25
    },

    # ==================== 8. 수리·개인 ====================
    "미용실 · 헤어살롱 · 바버샵": {
        "large": "수리·개인", "icon": "fa-scissors",
        "sales_man": 1350, "tx_cnt": 310, "card_share": 0.88, "visitors_per_tx": 1.08
    },
    "피부관리 · 에스테틱": {
        "large": "수리·개인", "icon": "fa-spa",
        "sales_man": 1580, "tx_cnt": 165, "card_share": 0.88, "visitors_per_tx": 1.95
    },
    "네일 · 속눈썹 · 뷰티샵": {
        "large": "수리·개인", "icon": "fa-hand-sparkles",
        "sales_man": 1180, "tx_cnt": 215, "card_share": 0.86, "visitors_per_tx": 1.05
    },
    "자동차 정비 · 세차 · 외장관리": {
        "large": "수리·개인", "icon": "fa-car-wrench",
        "sales_man": 2350, "tx_cnt": 290, "card_share": 0.88, "visitors_per_tx": 1.15
    },
    "세탁소 · 코인빨래방": {
        "large": "수리·개인", "icon": "fa-jug-detergent",
        "sales_man": 980, "tx_cnt": 490, "card_share": 0.85, "visitors_per_tx": 1.05
    },
    "마사지 · 체형관리 · 사우나": {
        "large": "수리·개인", "icon": "fa-hot-tub-person",
        "sales_man": 1950, "tx_cnt": 420, "card_share": 0.86, "visitors_per_tx": 1.35
    },
    "의류수선 · 생활용품 수리": {
        "large": "수리·개인", "icon": "fa-shirt",
        "sales_man": 780, "tx_cnt": 270, "card_share": 0.78, "visitors_per_tx": 1.05
    },
    "컴퓨터 · 휴대폰 · 가전 수리": {
        "large": "수리·개인", "icon": "fa-screwdriver",
        "sales_man": 1450, "tx_cnt": 220, "card_share": 0.84, "visitors_per_tx": 1.12
    },
    "웨딩 · 상조 · 개인서비스 기타": {
        "large": "수리·개인", "icon": "fa-heart",
        "sales_man": 2400, "tx_cnt": 115, "card_share": 0.80, "visitors_per_tx": 1.85
    },

    # ==================== 9. 교육 ====================
    "입시 · 보습 · 교과학원": {
        "large": "교육", "icon": "fa-graduation-cap",
        "sales_man": 2450, "tx_cnt": 86, "card_share": 0.88, "visitors_per_tx": 14.50
    },
    "요가 · 필라테스 교육원": {
        "large": "교육", "icon": "fa-person-praying",
        "sales_man": 1850, "tx_cnt": 96, "card_share": 0.89, "visitors_per_tx": 11.50
    },
    "음악 · 미술 · 예체능학원": {
        "large": "교육", "icon": "fa-palette",
        "sales_man": 1680, "tx_cnt": 92, "card_share": 0.88, "visitors_per_tx": 12.20
    },
    "태권도 · 무술 · 유아체육학원": {
        "large": "교육", "icon": "fa-medal",
        "sales_man": 1920, "tx_cnt": 112, "card_share": 0.89, "visitors_per_tx": 13.80
    },
    "외국어 · 어학원": {
        "large": "교육", "icon": "fa-language",
        "sales_man": 2650, "tx_cnt": 98, "card_share": 0.90, "visitors_per_tx": 12.80
    },
    "직업훈련 · 코딩 · 자격증학원": {
        "large": "교육", "icon": "fa-laptop-code",
        "sales_man": 2550, "tx_cnt": 88, "card_share": 0.88, "visitors_per_tx": 11.50
    },
    "유학 · 진로 · 교육컨설팅": {
        "large": "교육", "icon": "fa-chalkboard-user",
        "sales_man": 1750, "tx_cnt": 65, "card_share": 0.80, "visitors_per_tx": 2.40
    },

    # ==================== 10. 보건의료 ====================
    "내과 · 소아과 · 일반의원": {
        "large": "보건의료", "icon": "fa-stethoscope",
        "sales_man": 3850, "tx_cnt": 1360, "card_share": 0.90, "visitors_per_tx": 1.15
    },
    "치과의원 · 치과병원": {
        "large": "보건의료", "icon": "fa-tooth",
        "sales_man": 4250, "tx_cnt": 530, "card_share": 0.90, "visitors_per_tx": 1.65
    },
    "한의원 · 한방병원": {
        "large": "보건의료", "icon": "fa-mortar-pestle",
        "sales_man": 2850, "tx_cnt": 690, "card_share": 0.90, "visitors_per_tx": 1.25
    },
    "피부과 · 성형외과 · 비뇨기과": {
        "large": "보건의료", "icon": "fa-wand-magic-sparkles",
        "sales_man": 5200, "tx_cnt": 480, "card_share": 0.92, "visitors_per_tx": 1.20
    },
    "정형외과 · 외과 · 통증의원": {
        "large": "보건의료", "icon": "fa-bone",
        "sales_man": 4300, "tx_cnt": 1120, "card_share": 0.90, "visitors_per_tx": 1.18
    },
    "신경과 · 정신건강의학과": {
        "large": "보건의료", "icon": "fa-brain",
        "sales_man": 3100, "tx_cnt": 640, "card_share": 0.90, "visitors_per_tx": 1.10
    },
    "종합병원 · 일반/요양병원": {
        "large": "보건의료", "icon": "fa-hospital",
        "sales_man": 9600, "tx_cnt": 2400, "card_share": 0.91, "visitors_per_tx": 1.45
    },
    "심리상담 · 체형교정 · 기타보건": {
        "large": "보건의료", "icon": "fa-hand-holding-medical",
        "sales_man": 1750, "tx_cnt": 210, "card_share": 0.86, "visitors_per_tx": 1.25
    },
}


# 대분류별 기본 폴백 세부업종 구성 (점포 목록이 비어있는 예외 상황에서 사용)
LARGE_CATEGORY_DEFAULT_SUBS: Dict[str, List[Tuple[str, float]]] = {
    "음식": [
        ("한식 · 백반 · 국탕류", 0.34),
        ("카페 · 커피 · 음료", 0.22),
        ("분식 · 김밥 · 샌드위치", 0.13),
        ("요리주점 · 호프 · 포차", 0.11),
        ("치킨 · 피자 · 패스트푸드", 0.10),
        ("일식 · 초밥 · 돈가스", 0.10),
    ],
    "소매": [
        ("편의점", 0.28),
        ("의류 · 패션 · 신발 · 잡화", 0.24),
        ("약국 · 의료기기", 0.14),
        ("화장품 · 뷰티스토어", 0.12),
        ("슈퍼마켓 · 식자재마트", 0.11),
        ("청과 · 정육 · 반찬 · 식료품", 0.11),
    ],
    "과학·기술": [
        ("경영 · 창업 · 비즈니스 컨설팅", 0.26),
        ("변호사 · 법무사 · 노무 · 특허", 0.18),
        ("광고대행 · 마케팅 · 인쇄제작", 0.18),
        ("건축설계 · 토목 · 엔지니어링", 0.14),
        ("세무사 · 공인회계사", 0.13),
        ("인테리어 · 시각 · 제품 디자인", 0.11),
    ],
    "예술·스포츠": [
        ("헬스장 · 피트니스 · PT", 0.32),
        ("골프연습장 · 스크린골프", 0.20),
        ("노래연습장 · 코인노래방", 0.15),
        ("독서실 · 스터디카페", 0.13),
        ("당구장 · 볼링 · 테니스 · 구기", 0.11),
        ("PC방 · 게임장 · 복합오락", 0.09),
    ],
    "부동산": [
        ("공인중개사사무소 (주거·상가)", 0.72),
        ("부동산 중개법인 · 상업용중개", 0.12),
        ("부동산 임대 · 자산관리 · 분양", 0.09),
        ("부동산 컨설팅 · 경매 · 투자자문", 0.07),
    ],
    "숙박": [
        ("모텔 · 일반숙박업", 0.44),
        ("고시원 · 원룸텔 · 레지던스", 0.24),
        ("호텔 · 비즈니스호텔 · 리조트", 0.18),
        ("펜션 · 게스트하우스 · 민박", 0.14),
    ],
    "시설관리·임대": [
        ("건물청소 · 방역 · 소독 서비스", 0.24),
        ("인력공급 · 채용 · 고용알선", 0.20),
        ("여행사 · 항공/투어 예약", 0.17),
        ("전시 · 행사대행 · 사무지원", 0.15),
        ("생활 · 레저 · 산업장비 렌탈", 0.13),
        ("렌터카 · 운송장비 대여", 0.11),
    ],
    "수리·개인": [
        ("미용실 · 헤어살롱 · 바버샵", 0.36),
        ("피부관리 · 에스테틱", 0.18),
        ("네일 · 속눈썹 · 뷰티샵", 0.12),
        ("자동차 정비 · 세차 · 외장관리", 0.12),
        ("세탁소 · 코인빨래방", 0.11),
        ("마사지 · 체형관리 · 사우나", 0.11),
    ],
    "교육": [
        ("입시 · 보습 · 교과학원", 0.40),
        ("음악 · 미술 · 예체능학원", 0.18),
        ("요가 · 필라테스 교육원", 0.14),
        ("외국어 · 어학원", 0.10),
        ("태권도 · 무술 · 유아체육학원", 0.10),
        ("직업훈련 · 코딩 · 자격증학원", 0.08),
    ],
    "보건의료": [
        ("내과 · 소아과 · 일반의원", 0.30),
        ("치과의원 · 치과병원", 0.22),
        ("피부과 · 성형외과 · 비뇨기과", 0.20),
        ("한의원 · 한방병원", 0.15),
        ("정형외과 · 외과 · 통증의원", 0.08),
        ("종합병원 · 일반/요양병원", 0.05),
    ],
}


def calc_daily_visitors_per_store(tx_per_store_monthly: float, card_share: float, visitors_per_tx: float) -> float:
    """
    업소당 하루 평균 방문자 수 (명/일) 산출:
      (월 카드결제 건수 / 카드결제 비중) * 건당 방문·출석·내방 환산계수 / 30일
    """
    safe_card_share = max(0.25, min(1.0, card_share or 0.9))
    daily_visits = ((tx_per_store_monthly / safe_card_share) * (visitors_per_tx or 1.1)) / 30.0
    return round(max(1.0, daily_visits), 1)


def resolve_subcategory(
    cat_large: str,
    cat_medium: str,
    cat_small: str,
    store_name: str = ""
) -> str:
    """
    small_business 테이블의 (대분류, 중분류, 소분류, 상호명)을
    SUBCATEGORY_CONFIG_REGISTRY 의 표준 세부업종 키로 매핑합니다.
    """
    l = (cat_large or "").strip()
    m = (cat_medium or "").strip()
    s = (cat_small or "").strip()
    nm = (store_name or "").strip()

    # 1. 음식
    if "음식" in l or "요식" in l:
        if "비알코올" in m or "비알콜" in m or "카페" in s or "커피" in s:
            return "카페 · 커피 · 음료"
        if "주점" in m or "주점" in s or "생맥주" in s:
            return "요리주점 · 호프 · 포차"
        if "일식" in m or "일식" in s or "초밥" in s:
            return "일식 · 초밥 · 돈가스"
        if "서양식" in m or "양식" in s or "파스타" in s or "스테이크" in s or "레스토랑" in s:
            return "양식 · 브런치 · 파스타"
        if "중식" in m or "중국" in s or "마라" in s or "동남아" in m or "베트남" in s or "외국" in m:
            return "중식 · 마라 · 아시안"
        if "구내식당" in m or "뷔페" in m or "구내식당" in s or "뷔페" in s:
            return "구내식당 · 뷔페"
        if "기타 간이" in m or "간이" in m:
            if "빵" in s or "도넛" in s or "제과" in s or "떡" in s or "한과" in s:
                return "베이커리 · 디저트 · 떡"
            if "치킨" in s or "피자" in s or "버거" in s:
                return "치킨 · 피자 · 패스트푸드"
            return "분식 · 김밥 · 샌드위치"
        if any(k in s for k in ("구이", "고기", "족발", "보쌈", "횟집", "해산물", "곱창")):
            return "구이 · 고기 · 해산물"
        return "한식 · 백반 · 국탕류"

    # 2. 소매
    if "소매" in l:
        if "편의점" in s:
            return "편의점"
        if "종합 소매" in m or "슈퍼" in s:
            return "슈퍼마켓 · 식자재마트"
        if "약국" in s or "의료기기" in s:
            return "약국 · 의료기기"
        if "화장품" in s or "의약·화장품" in m:
            return "화장품 · 뷰티스토어"
        if "섬유" in m or "의복" in m or "의류" in s or "신발" in s or "가방" in s or "잡화" in s:
            return "의류 · 패션 · 신발 · 잡화"
        if "식료품" in m or "정육" in s or "청과" in s or "채소" in s or "수산" in s or "반찬" in s:
            return "청과 · 정육 · 반찬 · 식료품"
        if "가전" in m or "통신" in m or "핸드폰" in s or "컴퓨터" in s:
            return "휴대폰 · 가전 · 컴퓨터"
        if "오락용품" in m or "문구" in s or "서점" in s or "운동용품" in s or "장난감" in s:
            return "문구 · 서점 · 스포츠 · 완구"
        if "식물" in m or "꽃" in s or "장식품" in m or "기념품" in s:
            return "꽃집 · 화원 · 기프트샵"
        return "생활용품 · 철물 · 주유/기타소매"

    # 3. 과학·기술
    if "과학" in l or "기술" in l:
        if "법무" in m or any(k in s for k in ("변호사", "법무사", "변리사", "행정사", "노무사")):
            return "변호사 · 법무사 · 노무 · 특허"
        if "회계" in m or "세무" in m or "세무사" in s or "회계사" in s:
            return "세무사 · 공인회계사"
        if "컨설팅" in m or "시장 조사" in m or "컨설팅" in s:
            return "경영 · 창업 · 비즈니스 컨설팅"
        if "기술 서비스" in m or "건축" in s or "엔지니어링" in s or "설계" in s:
            return "건축설계 · 토목 · 엔지니어링"
        if "디자인" in m or "디자인" in s:
            return "인테리어 · 시각 · 제품 디자인"
        if "광고" in m or "인쇄" in m or "광고" in s or "명함" in s or "간판" in s:
            return "광고대행 · 마케팅 · 인쇄제작"
        if "사진" in m or "사진" in s:
            return "사진관 · 스튜디오 촬영"
        return "번역 · 지식재산 · 전문과학 기타"

    # 4. 예술·스포츠
    if "예술" in l or "스포츠" in l:
        if "헬스" in s or "종합 스포츠" in s or "체력" in s:
            return "헬스장 · 피트니스 · PT"
        if "골프" in s:
            return "골프연습장 · 스크린골프"
        if any(k in s for k in ("당구", "볼링", "테니스", "탁구", "스포츠시설")):
            return "당구장 · 볼링 · 테니스 · 구기"
        if "독서실" in s or "스터디" in s or "도서관" in m:
            return "독서실 · 스터디카페"
        if "노래" in s:
            return "노래연습장 · 코인노래방"
        if "복권" in s:
            return "복권 · 로또 판매점"
        return "PC방 · 게임장 · 복합오락"

    # 5. 부동산
    if "부동산" in l:
        if any(k in nm for k in ("컨설팅", "경매", "자문", "투자", "리츠", "에셋")):
            return "부동산 컨설팅 · 경매 · 투자자문"
        if any(k in nm for k in ("관리", "임대", "개발", "디벨로퍼", "분양", "피엠", "PM", "빌딩")):
            return "부동산 임대 · 자산관리 · 분양"
        if "법인" in nm:
            return "부동산 중개법인 · 상업용중개"
        return "공인중개사사무소 (주거·상가)"

    # 6. 숙박
    if "숙박" in l:
        if "호텔" in s or "리조트" in s or "콘도" in s or "호텔" in nm:
            return "호텔 · 비즈니스호텔 · 리조트"
        if "기숙사" in s or "고시원" in s or "고시" in nm or "원룸텔" in nm or "리빙텔" in nm:
            return "고시원 · 원룸텔 · 레지던스"
        if "펜션" in s or "캠핑" in s or "글램핑" in s or "민박" in s or "게스트" in nm:
            return "펜션 · 게스트하우스 · 민박"
        return "모텔 · 일반숙박업"

    # 7. 시설관리·임대
    if "시설" in l or "임대" in l:
        if "청소" in m or "방제" in m or "소독" in s:
            return "건물청소 · 방역 · 소독 서비스"
        if "고용" in m or "인력" in s:
            return "인력공급 · 채용 · 고용알선"
        if "여행" in m or "여행" in s:
            return "여행사 · 항공/투어 예약"
        if "운송장비" in m or "자동차 대여" in s or "렌터카" in nm:
            return "렌터카 · 운송장비 대여"
        if "대여" in m or "대여" in s or "만화방" in s:
            return "생활 · 레저 · 산업장비 렌탈"
        if "시설관리" in m or "조경" in m or "유지·관리" in s:
            return "빌딩 · 사업시설 유지관리 · 조경"
        return "전시 · 행사대행 · 사무지원"

    # 8. 수리·개인
    if "수리" in l or "개인" in l:
        if "미용실" in s or "두발" in s:
            return "미용실 · 헤어살롱 · 바버샵"
        if "피부" in s:
            return "피부관리 · 에스테틱"
        if "네일" in s:
            return "네일 · 속눈썹 · 뷰티샵"
        if "자동차" in m or "정비" in s or "세차" in s:
            return "자동차 정비 · 세차 · 외장관리"
        if "세탁" in m or "빨래" in s:
            return "세탁소 · 코인빨래방"
        if "욕탕" in m or "신체관리" in m or "마사지" in s or "사우나" in s or "목욕" in s:
            return "마사지 · 체형관리 · 사우나"
        if "컴퓨터" in m or "가전제품" in m or "통신장비" in m:
            return "컴퓨터 · 휴대폰 · 가전 수리"
        if "가정용품 수리" in m or "수선" in s:
            return "의류수선 · 생활용품 수리"
        return "웨딩 · 상조 · 개인서비스 기타"

    # 9. 교육
    if "교육" in l or "학원" in l:
        if "입시" in s or "교과" in s or "일반 교육" in m:
            return "입시 · 보습 · 교과학원"
        if "요가" in s or "필라테스" in s:
            return "요가 · 필라테스 교육원"
        if "음악" in s or "미술" in s or "예술" in s:
            return "음악 · 미술 · 예체능학원"
        if "태권도" in s or "무술" in s:
            return "태권도 · 무술 · 유아체육학원"
        if "외국어" in s or "어학" in s:
            return "외국어 · 어학원"
        if "교육 지원" in m or "컨설팅" in s:
            return "유학 · 진로 · 교육컨설팅"
        return "직업훈련 · 코딩 · 자격증학원"

    # 10. 보건의료
    if "보건" in l or "의료" in l:
        if "치과" in s:
            return "치과의원 · 치과병원"
        if "한의원" in s or "한방" in s:
            return "한의원 · 한방병원"
        if "피부" in s or "성형" in s or "비뇨기" in s:
            return "피부과 · 성형외과 · 비뇨기과"
        if "외과" in s or "정형" in s:
            return "정형외과 · 외과 · 통증의원"
        if "신경" in s or "정신" in s:
            return "신경과 · 정신건강의학과"
        if "병원" in m or "병원" in s:
            return "종합병원 · 일반/요양병원"
        if "기타 보건" in m or "유사 의료" in s:
            return "심리상담 · 체형교정 · 기타보건"
        return "내과 · 소아과 · 일반의원"

    # 미분류 기타 시 중분류/소분류 실명 그대로 보존 (기타 세부 서비스 A/B 사용 금지)
    fallback_label = s or m or l or "생활밀착 전문서비스"
    return fallback_label


def get_subcategory_profile(sub_name: str, cat_large: str = "") -> Dict[str, Any]:
    """세부업종명에 해당하는 단위경제 프로파일 반환"""
    if sub_name in SUBCATEGORY_CONFIG_REGISTRY:
        return SUBCATEGORY_CONFIG_REGISTRY[sub_name]

    # 동적 생성 라벨일 경우 대분류 대표값 참조
    default_subs = LARGE_CATEGORY_DEFAULT_SUBS.get(cat_large, [])
    if default_subs:
        first_sub = default_subs[0][0]
        if first_sub in SUBCATEGORY_CONFIG_REGISTRY:
            return SUBCATEGORY_CONFIG_REGISTRY[first_sub]

    return {
        "large": cat_large or "전문서비스",
        "icon": "fa-store",
        "sales_man": 1650,
        "tx_cnt": 320,
        "card_share": 0.85,
        "visitors_per_tx": 1.25,
    }


def build_radius_sector_analytics(stores: List[Dict[str, Any]], location_factor: float = 1.0) -> Dict[str, Any]:
    """
    반경 내 실제 점포 리스트(전수)를 받아:
    - total_count
    - category_large_distribution
    - category_medium_top (정규화 세부업종 TOP)
    - card_sales_sectors (대분류 + 세부업종 계층별 점포수, 월카드매출, 결제건수, 건당단가, 업소당 일방문자 수)
    를 일괄 산출합니다.
    """
    total_count = len(stores)
    if total_count == 0:
        return {
            "total_count": 0,
            "category_large_distribution": [],
            "category_medium_top": [],
            "card_sales_sectors": [],
            "monthly_total_sales_man": 0,
            "monthly_total_count": 0,
            "avg_daily_visitors_per_store": 0.0,
        }

    loc_mult = max(0.82, min(1.28, location_factor or 1.0))

    large_counts: Dict[str, int] = {}
    sub_global_counts: Dict[str, int] = {}
    large_to_subs: Dict[str, Dict[str, int]] = {}

    for st in stores:
        c_large = (st.get("cat_large") or "전문서비스").strip()
        c_med = (st.get("cat_medium") or "").strip()
        c_sml = (st.get("cat_small") or "").strip()
        s_name = (st.get("name") or "").strip()

        sub_label = resolve_subcategory(c_large, c_med, c_sml, s_name)

        large_counts[c_large] = large_counts.get(c_large, 0) + 1
        sub_global_counts[sub_label] = sub_global_counts.get(sub_label, 0) + 1
        if c_large not in large_to_subs:
            large_to_subs[c_large] = {}
        large_to_subs[c_large][sub_label] = large_to_subs[c_large].get(sub_label, 0) + 1

    large_distribution = []
    card_sales_sectors = []
    grand_sales_man = 0
    grand_tx_cnt = 0
    grand_daily_visitors = 0.0

    for c_large, l_cnt in sorted(large_counts.items(), key=lambda x: x[1], reverse=True):
        l_ratio = round((l_cnt / total_count) * 100.0, 1)
        large_distribution.append({
            "category": c_large,
            "count": l_cnt,
            "ratio": l_ratio,
        })

        sub_map = large_to_subs.get(c_large, {})
        sub_rows = []
        sector_sales_man = 0
        sector_tx_cnt = 0
        sector_daily_visitors_total = 0.0

        for sub_name, s_cnt in sorted(sub_map.items(), key=lambda x: x[1], reverse=True):
            prof = get_subcategory_profile(sub_name, c_large)
            unit_sales = prof["sales_man"] * loc_mult
            unit_tx = prof["tx_cnt"] * loc_mult

            s_sales_man = max(10, round(s_cnt * unit_sales))
            s_tx_cnt = max(5, round(s_cnt * unit_tx))
            s_avg_pay = round((s_sales_man * 10000) / s_tx_cnt) if s_tx_cnt > 0 else 25000

            daily_per_store = calc_daily_visitors_per_store(
                tx_per_store_monthly=(s_tx_cnt / max(1, s_cnt)),
                card_share=prof["card_share"],
                visitors_per_tx=prof["visitors_per_tx"],
            )
            sub_total_daily = round(daily_per_store * s_cnt, 1)

            sector_sales_man += s_sales_man
            sector_tx_cnt += s_tx_cnt
            sector_daily_visitors_total += sub_total_daily

            sub_rows.append({
                "name": sub_name,
                "icon": prof.get("icon", "fa-tag"),
                "store_count": s_cnt,
                "store_ratio": round((s_cnt / l_cnt) * 100.0, 1) if l_cnt > 0 else 0.0,
                "monthly_sales_man": s_sales_man,
                "monthly_count": s_tx_cnt,
                "avg_payment": s_avg_pay,
                "daily_visitors_per_store": daily_per_store,
                "total_daily_visitors": round(sub_total_daily),
            })

        sector_avg_pay = round((sector_sales_man * 10000) / sector_tx_cnt) if sector_tx_cnt > 0 else 25000
        sector_daily_per_store = round(sector_daily_visitors_total / max(1, l_cnt), 1)
        top_sub_names = []
        for sr in sub_rows[:3]:
            clean_nm = sr["name"].split("(")[0].strip()
            parts = [p.strip() for p in clean_nm.split("·") if p.strip()]
            short_nm = f"{parts[0]}·{parts[1]}" if len(parts) >= 2 and len(parts[0]) <= 2 else (parts[0] if parts else clean_nm)
            top_sub_names.append(short_nm)
        sub_summary_label = " / ".join(top_sub_names) + (" 등" if len(sub_rows) > 3 else "")

        grand_sales_man += sector_sales_man
        grand_tx_cnt += sector_tx_cnt
        grand_daily_visitors += sector_daily_visitors_total

        card_sales_sectors.append({
            "category": c_large,
            "store_count": l_cnt,
            "ratio": l_ratio,
            "monthly_sales_man": sector_sales_man,
            "monthly_count": sector_tx_cnt,
            "avg_payment": sector_avg_pay,
            "daily_visitors_per_store": sector_daily_per_store,
            "total_daily_visitors": round(sector_daily_visitors_total),
            "sub_summary_label": sub_summary_label,
            "sub_categories": sub_rows,
        })

    medium_top = [
        {
            "category": s_cat,
            "count": cnt,
            "ratio": round((cnt / total_count) * 100.0, 1),
        }
        for s_cat, cnt in sorted(sub_global_counts.items(), key=lambda x: x[1], reverse=True)[:12]
    ]

    return {
        "total_count": total_count,
        "category_large_distribution": large_distribution,
        "category_medium_top": medium_top,
        "card_sales_sectors": card_sales_sectors,
        "monthly_total_sales_man": grand_sales_man,
        "monthly_total_count": grand_tx_cnt,
        "avg_daily_visitors_per_store": round(grand_daily_visitors / max(1, total_count), 1),
    }


# ==================== 동적 임대수익·적정가·추천업종 설정 레지스트리 ====================
RENT_VALUATION_CONFIG: Dict[str, Any] = {
    # 대분류별 표준 매출 대비 임대료 부담률 (월세 / 월매출)
    "rent_to_sales_ratio_by_large": {
        "음식": 0.088,
        "소매": 0.068,
        "보건의료": 0.105,
        "교육": 0.112,
        "예술·스포츠": 0.115,
        "수리·개인": 0.102,
        "과학·기술": 0.095,
        "부동산": 0.090,
        "숙박": 0.125,
        "시설관리·임대": 0.095,
    },
    # 층수별 상가 임대료 보정 계수
    "floor_rent_multiplier": {
        "1층": 1.18,
        "지상저층": 0.86,
        "지상중고층": 0.72,
        "지하": 0.62,
        "일반": 1.00,
    },
    # 상가 적정 매입가 산출 목표 수익률(캡레이트)
    "commercial_cap_rates": {"y55": 0.055, "y65": 0.065, "y75": 0.075},
    "deposit_months_commercial": 12,
    # 주택 전월세 시장 전환율 (한국부동산원 공표 기준 동적 참조치)
    "residential_jeonse_to_monthly_rate": 0.054,
    # 주택 적정가 입지 가감 보정률 (최대 합산 ±10% 이내 캡)
    "residential_adjustments": {
        "초역세권": 0.04,
        "역세권": 0.02,
        "비역세권": -0.025,
        "우수학군": 0.045,
        "초품아": 0.018,
        "고전세가율": 0.015,
    },
    "residential_bid_ratio_low": 0.82,
    "residential_bid_ratio_high": 0.88,
    "residential_floor_ratio": 0.78,
}

# 추천·유치업종 평가 후보군 (SUBCATEGORY_CONFIG_REGISTRY와 1:1 키 연동)
RECOMMENDATION_CANDIDATES: List[Dict[str, Any]] = [
    {"sector": "카페 · 커피 · 음료", "floors": ["1층", "일반"], "min_py": 5, "max_py": 45, "ages": ["twenties", "thirties"], "demand": "balanced", "family": "single", "income": "any", "ideal_200": 4, "sat_200": 11, "tag": "유동인구·직장인·2030 회전형"},
    {"sector": "편의점", "floors": ["1층", "일반"], "min_py": 10, "max_py": 35, "ages": ["twenties", "thirties", "forties"], "demand": "balanced", "family": "single", "income": "any", "ideal_200": 2, "sat_200": 6, "tag": "1인가구·고유동 24시간 생필품"},
    {"sector": "베이커리 · 디저트 · 떡", "floors": ["1층", "일반"], "min_py": 8, "max_py": 45, "ages": ["twenties", "thirties", "forties"], "demand": "residential", "family": "family", "income": "high", "ideal_200": 2, "sat_200": 6, "tag": "가족·고소득 주거배후 테이크아웃"},
    {"sector": "분식 · 김밥 · 샌드위치", "floors": ["1층", "일반"], "min_py": 7, "max_py": 30, "ages": ["under_20s", "twenties", "thirties"], "demand": "balanced", "family": "single", "income": "any", "ideal_200": 2, "sat_200": 7, "tag": "점심·간편식 고회전 업종"},
    {"sector": "한식 · 백반 · 국탕류", "floors": ["1층", "지상저층", "일반"], "min_py": 12, "max_py": 65, "ages": ["thirties", "forties", "fifties"], "demand": "office", "family": "any", "income": "any", "ideal_200": 4, "sat_200": 12, "tag": "직장인 점심·중장년 고정 객수"},
    {"sector": "일식 · 초밥 · 돈가스", "floors": ["1층", "지상저층", "일반"], "min_py": 10, "max_py": 50, "ages": ["twenties", "thirties", "forties"], "demand": "office", "family": "any", "income": "high", "ideal_200": 2, "sat_200": 7, "tag": "고객단가 오피스·주거 복합 외식"},
    {"sector": "양식 · 브런치 · 파스타", "floors": ["1층", "지상저층", "일반"], "min_py": 14, "max_py": 60, "ages": ["twenties", "thirties"], "demand": "balanced", "family": "single", "income": "high", "ideal_200": 2, "sat_200": 6, "tag": "고소득·2030 트렌드 외식"},
    {"sector": "구이 · 고기 · 해산물", "floors": ["1층", "지상저층", "일반"], "min_py": 20, "max_py": 100, "ages": ["thirties", "forties", "fifties"], "demand": "office", "family": "family", "income": "any", "ideal_200": 3, "sat_200": 9, "tag": "저녁 회식·가족 외식 고매출"},
    {"sector": "치킨 · 피자 · 패스트푸드", "floors": ["1층", "일반"], "min_py": 8, "max_py": 35, "ages": ["twenties", "thirties", "forties"], "demand": "residential", "family": "any", "income": "any", "ideal_200": 2, "sat_200": 7, "tag": "주거배후 배달·포장 특화"},
    {"sector": "요리주점 · 호프 · 포차", "floors": ["1층", "지하", "지상저층"], "min_py": 15, "max_py": 65, "ages": ["twenties", "thirties", "forties"], "demand": "office", "family": "single", "income": "any", "ideal_200": 3, "sat_200": 9, "tag": "저녁 유동인구·직장인 2차 상권"},
    {"sector": "약국 · 의료기기", "floors": ["1층", "일반"], "min_py": 10, "max_py": 40, "ages": ["forties", "fifties", "sixties_plus"], "demand": "residential", "family": "family", "income": "any", "ideal_200": 2, "sat_200": 5, "tag": "병의원 연계 고안정·장기임차"},
    {"sector": "청과 · 정육 · 반찬 · 식료품", "floors": ["1층", "일반"], "min_py": 8, "max_py": 35, "ages": ["thirties", "forties", "fifties", "sixties_plus"], "demand": "residential", "family": "family", "income": "any", "ideal_200": 2, "sat_200": 6, "tag": "아파트·주거밀집 생활밀착형"},
    {"sector": "슈퍼마켓 · 식자재마트", "floors": ["1층", "일반"], "min_py": 35, "max_py": 300, "ages": ["thirties", "forties", "fifties", "sixties_plus"], "demand": "residential", "family": "family", "income": "any", "ideal_200": 1, "sat_200": 4, "tag": "중대형 주거배후 필수 생필품"},
    {"sector": "미용실 · 헤어살롱 · 바버샵", "floors": ["1층", "지상저층", "지상중고층", "일반"], "min_py": 10, "max_py": 50, "ages": ["twenties", "thirties", "forties"], "demand": "residential", "family": "any", "income": "any", "ideal_200": 3, "sat_200": 10, "tag": "고정 단골형 생활서비스"},
    {"sector": "피부관리 · 에스테틱", "floors": ["지상저층", "지상중고층", "1층"], "min_py": 8, "max_py": 40, "ages": ["twenties", "thirties", "forties"], "demand": "balanced", "family": "single", "income": "high", "ideal_200": 2, "sat_200": 7, "tag": "고소득 여성·예약제 중상층 적합"},
    {"sector": "세탁소 · 코인빨래방", "floors": ["1층", "일반"], "min_py": 8, "max_py": 30, "ages": ["twenties", "thirties"], "demand": "residential", "family": "single", "income": "any", "ideal_200": 1, "sat_200": 5, "tag": "1인가구 밀집 무인·안정 수익"},
    {"sector": "내과 · 소아과 · 일반의원", "floors": ["지상저층", "지상중고층", "1층"], "min_py": 30, "max_py": 180, "ages": ["under_20s", "forties", "fifties", "sixties_plus"], "demand": "residential", "family": "family", "income": "any", "ideal_200": 2, "sat_200": 6, "tag": "고신뢰·장기임차 우량 임차인"},
    {"sector": "치과의원 · 치과병원", "floors": ["지상저층", "지상중고층", "1층"], "min_py": 25, "max_py": 120, "ages": ["thirties", "forties", "fifties", "sixties_plus"], "demand": "balanced", "family": "any", "income": "high", "ideal_200": 2, "sat_200": 6, "tag": "상층부 입점 가능 우량 메디컬"},
    {"sector": "한의원 · 한방병원", "floors": ["지상저층", "지상중고층", "1층"], "min_py": 20, "max_py": 90, "ages": ["thirties", "forties", "fifties", "sixties_plus"], "demand": "balanced", "family": "any", "income": "high", "ideal_200": 2, "sat_200": 6, "tag": "직장인·중장년 고신뢰 메디컬"},
    {"sector": "요가 · 필라테스 교육원", "floors": ["지상저층", "지상중고층"], "min_py": 18, "max_py": 70, "ages": ["twenties", "thirties", "forties"], "demand": "balanced", "family": "single", "income": "high", "ideal_200": 2, "sat_200": 6, "tag": "2030 여성·직장인 상층부 핵심"},
    {"sector": "입시 · 보습 · 교과학원", "floors": ["지상저층", "지상중고층"], "min_py": 20, "max_py": 150, "ages": ["under_20s", "forties"], "demand": "residential", "family": "family", "income": "high", "ideal_200": 3, "sat_200": 10, "tag": "학세권·가족밀집 상층부 핵심"},
    {"sector": "헬스장 · 피트니스 · PT", "floors": ["지하", "지상저층", "지상중고층"], "min_py": 25, "max_py": 250, "ages": ["twenties", "thirties", "forties"], "demand": "balanced", "family": "single", "income": "any", "ideal_200": 2, "sat_200": 6, "tag": "지하·중대형 공실 해소 대표 업종"},
    {"sector": "골프연습장 · 스크린골프", "floors": ["지하", "지상중고층"], "min_py": 45, "max_py": 300, "ages": ["thirties", "forties", "fifties"], "demand": "office", "family": "any", "income": "high", "ideal_200": 1, "sat_200": 4, "tag": "지하·대형 고소득 레저 특화"},
    {"sector": "독서실 · 스터디카페", "floors": ["지상저층", "지상중고층", "지하"], "min_py": 25, "max_py": 120, "ages": ["under_20s", "twenties"], "demand": "residential", "family": "family", "income": "any", "ideal_200": 1, "sat_200": 4, "tag": "무인운영·학군/대학가 상층부 적합"},
    {"sector": "세무사 · 공인회계사", "floors": ["지상저층", "지상중고층"], "min_py": 12, "max_py": 80, "ages": ["thirties", "forties", "fifties"], "demand": "office", "family": "any", "income": "any", "ideal_200": 2, "sat_200": 7, "tag": "오피스 상층부 안정 임차"},
]

AGE_KEY_LABELS_KR: Dict[str, str] = {
    "under_20s": "10대 이하",
    "twenties": "20대",
    "thirties": "30대",
    "forties": "40대",
    "fifties": "50대",
    "sixties_plus": "60대 이상",
}


def _normalize_floor_bucket(floor_str: Optional[str], address: str = "") -> str:
    txt = f"{floor_str or ''} {address or ''}"
    import re
    if any(k in txt for k in ("지하", "지층", "B1", "B2", "b1", "b2")):
        return "지하"
    if re.search(r'(?:^|[\s,])1\s*층|제\s*1\s*층|10[1-9]호', txt):
        return "1층"
    m = re.search(r'(\d+)\s*층', txt)
    if m:
        fl = int(m.group(1))
        if fl <= 1:
            return "1층"
        if fl <= 3:
            return "지상저층"
        return "지상중고층"
    return "일반"


def _extract_top_ages(age_dist: Dict[str, Any]) -> Tuple[List[Tuple[str, str, float]], float]:
    """연령대 분포에서 상위 2개 주연령층과 20~30대 비중(%) 산출"""
    if not isinstance(age_dist, dict) or not age_dist:
        return [("thirties", "30대", 20.0), ("forties", "40대", 20.0)], 36.0
    total = sum(float(v or 0) for v in age_dist.values())
    if total <= 0:
        return [("thirties", "30대", 20.0), ("forties", "40대", 20.0)], 36.0
    ranked = []
    for k, v in age_dist.items():
        if k in AGE_KEY_LABELS_KR:
            ranked.append((k, AGE_KEY_LABELS_KR[k], round(float(v or 0) / total * 100.0, 1)))
    ranked.sort(key=lambda x: -x[2])
    pct_2030 = round((float(age_dist.get("twenties") or 0) + float(age_dist.get("thirties") or 0)) / total * 100.0, 1)
    return ranked[:2], pct_2030


def _estimate_income_man(demographics: Dict[str, Any], address: str = "", realprice_py_man: float = 0.0) -> Tuple[int, str]:
    """가구 월평균 추정 소득(만원) 및 등급 라벨 산출"""
    inc = demographics.get("income_level") if isinstance(demographics, dict) else None
    if isinstance(inc, dict) and inc.get("monthly_income_man"):
        val = int(inc["monthly_income_man"])
        return val, str(inc.get("income_display") or f"월 약 {val:,}만원")
    addr = str(address or "")
    if any(k in addr for k in ("강남구", "서초구", "송파구", "용산구", "성동구", "분당", "과천")):
        base = 760
    elif any(k in addr for k in ("마포구", "양천구", "강동구", "영등포구", "광진구", "수지", "판교", "송도", "동탄", "하남")):
        base = 630
    elif "서울" in addr or "경기" in addr or "세종" in addr:
        base = 520
    else:
        base = 440
    if realprice_py_man >= 4500:
        base = max(base, 720)
    elif realprice_py_man >= 2800:
        base = max(base, 590)
    elif realprice_py_man >= 1800:
        base = max(base, 500)
    tier = "상위 고소득" if base >= 680 else ("중상위 소득" if base >= 550 else "중위 생활소득")
    return base, f"월 약 {base:,}만원 ({tier})"


def build_commercial_biz_and_rent_analysis(
    lat: float,
    lng: float,
    radius_m: float,
    demographics: Dict[str, Any],
    area_size_py: Optional[float],
    floor_str: Optional[str],
    address: str,
    small_business_db_path: str,
    comm_realprice_grid: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    상가·근생·숙박 전용 [추천·유치업종 TOP 5 + 과밀 회피업종 + 추정 임대수익/적정 매입가] 분석 엔진.
    반경 내 실측 동종업체 수 · 가구당 인구수 · 소득수준 · 유동인구 · 주연령층 · 업종당 매출액을 종합 반영.
    """
    import math
    import os
    import sqlite3

    eff_radius = max(200.0, float(radius_m or 500.0))
    eff_py = float(area_size_py or 0.0)
    if eff_py <= 0:
        eff_py = 22.0  # 면적 미입력 시 표준 근린상가 22평 기준 참고치
        area_assumed = True
    else:
        area_assumed = False

    floor_bucket = _normalize_floor_bucket(floor_str, address)

    # 1. small_business.db 반경 내 동종업체 실측 집계 (200m & 선택 반경 동시 집계)
    sub_cnt_200: Dict[str, int] = {}
    sub_cnt_rad: Dict[str, int] = {}
    total_200 = 0
    total_rad = 0
    if small_business_db_path and os.path.exists(small_business_db_path):
        try:
            q_rad = max(eff_radius, 500.0)
            lat_d = (q_rad + 120.0) / 111000.0
            lng_d = (q_rad + 120.0) / 88000.0
            conn = sqlite3.connect(small_business_db_path, timeout=10)
            cur = conn.cursor()
            rows = cur.execute(
                """
                SELECT cat_large_name, cat_medium_name, cat_small_name, name, lat, lng
                FROM small_business
                WHERE lat BETWEEN ? AND ? AND lng BETWEEN ? AND ?
                """,
                (lat - lat_d, lat + lat_d, lng - lng_d, lng + lng_d),
            ).fetchall()
            conn.close()

            for c_l, c_m, c_s, nm, sla, slo in rows:
                if sla is None or slo is None:
                    continue
                dm = math.hypot((float(sla) - lat) * 111000.0, (float(slo) - lng) * 88700.0)
                if dm > eff_radius:
                    continue
                sub = resolve_subcategory(c_l or "", c_m or "", c_s or "", nm or "")
                sub_cnt_rad[sub] = sub_cnt_rad.get(sub, 0) + 1
                total_rad += 1
                if dm <= 200.0:
                    sub_cnt_200[sub] = sub_cnt_200.get(sub, 0) + 1
                    total_200 += 1
        except Exception:
            pass

    # 상권 밀집도 기반 입지 매출 계수
    if total_200 >= 150:
        loc_factor = 1.15
    elif total_200 >= 60:
        loc_factor = 1.06
    elif total_200 >= 20:
        loc_factor = 1.00
    else:
        loc_factor = 0.90

    # 2. 6대 상권 지표 정리
    res_pop = int(demographics.get("residential_population") or 0)
    wrk_pop = int(demographics.get("workplace_population") or 0)
    households = max(1, int(demographics.get("households") or max(1, res_pop // 2)))
    pop_per_hh = round(res_pop / households, 2) if res_pop > 0 else 2.2
    # 가구당 인구수 기반 1~2인 가구 비중 추정
    single_two_pct = round(max(24.0, min(78.0, (3.35 - pop_per_hh) * 44.0)), 1)
    office_ratio = round(wrk_pop / max(1, res_pop + wrk_pop) * 100.0, 1)
    is_office_dom = office_ratio >= 41.0
    is_single_dom = pop_per_hh <= 2.25 or single_two_pct >= 48.0

    fp250 = demographics.get("floating_population_250") or {}
    wkday_fp = int(fp250.get("weekday") or 0)
    wkend_fp = int(fp250.get("weekend") or 0)
    avg_fp = int((wkday_fp * 5 + wkend_fp * 2) / 7) if (wkday_fp or wkend_fp) else int(fp250.get("total") or 0)

    top_ages, pct_2030 = _extract_top_ages(demographics.get("age_distribution") or {})
    top_age_keys = [a[0] for a in top_ages]
    top_age_label = " · ".join(f"{a[1]}({a[2]}%)" for a in top_ages)

    comm_price_py = float((comm_realprice_grid or {}).get("avg_price_per_pyeong") or 0.0)
    income_man, income_display = _estimate_income_man(demographics, address, comm_price_py)
    is_high_income = income_man >= 600

    # 반경 내 점포당 월평균 추정 매출액
    total_sales_rad = 0.0
    for s_nm, s_c in sub_cnt_rad.items():
        prof = get_subcategory_profile(s_nm, "")
        total_sales_rad += s_c * prof["sales_man"] * loc_factor
    avg_store_sales_man = int(round(total_sales_rad / max(1, total_rad))) if total_rad > 0 else int(round(2100 * loc_factor))

    # 3. 후보 업종별 다변수 적합도 점수화
    cfg = RENT_VALUATION_CONFIG
    fl_mult = cfg["floor_rent_multiplier"].get(floor_bucket, 1.0)
    scored_list: List[Dict[str, Any]] = []
    avoid_list: List[Dict[str, Any]] = []

    for cand in RECOMMENDATION_CANDIDATES:
        sec = cand["sector"]
        prof = get_subcategory_profile(sec, "")
        large_cat = prof.get("large", "음식")
        unit_sales = int(round(prof["sales_man"] * loc_factor))
        c200 = int(sub_cnt_200.get(sec, 0))
        crad = int(sub_cnt_rad.get(sec, 0))

        # (a) 층수·면적 적합도 (최대 32점)
        score = 0.0
        reasons: List[str] = []
        if floor_bucket in cand["floors"] or floor_bucket == "일반":
            score += 20.0
        else:
            score += 5.0  # 층수 비적합 페널티

        if cand["min_py"] <= eff_py <= cand["max_py"]:
            score += 12.0
        elif (cand["min_py"] * 0.7) <= eff_py <= (cand["max_py"] * 1.4):
            score += 7.0
        else:
            score += 2.0

        # (b) 배후수요·주연령층·가구당인구·소득·유동인구 적합도 (최대 36점)
        if cand["demand"] == "balanced" or (cand["demand"] == "office" and is_office_dom) or (cand["demand"] == "residential" and not is_office_dom):
            score += 11.0
            reasons.append("오피스·직장인 밀집 적합" if is_office_dom and cand["demand"] == "office" else ("주거배후 밀집 적합" if cand["demand"] == "residential" else "복합 배후수요 적합"))
        else:
            score += 4.5

        age_hits = [AGE_KEY_LABELS_KR[ak] for ak in top_age_keys if ak in cand["ages"]]
        if age_hits:
            score += 9.0
            reasons.append(f"주연령층({', '.join(age_hits)}) 일치")
        else:
            score += 3.5

        if cand["family"] == "any" or (cand["family"] == "single" and is_single_dom) or (cand["family"] == "family" and not is_single_dom):
            score += 7.0
            if cand["family"] == "single" and is_single_dom:
                reasons.append(f"가구당 {pop_per_hh}인(1~2인가구↑)")
            elif cand["family"] == "family" and not is_single_dom:
                reasons.append(f"가구당 {pop_per_hh}인(가족형)")
        else:
            score += 3.0

        if cand["income"] == "any" or (cand["income"] == "high" and is_high_income):
            score += 5.0
            if cand["income"] == "high" and is_high_income:
                reasons.append(f"고소득({income_man}만/월) 적합")
        else:
            score += 2.0

        if avg_fp >= 2500 and floor_bucket in ("1층", "일반"):
            score += 4.0
        elif avg_fp >= 1200:
            score += 2.5

        # (c) 동종업체 수(포화도) 점수 (최대 22점)
        sat_lim = cand["sat_200"]
        ideal_lim = cand["ideal_200"]
        if c200 <= max(1, ideal_lim // 2) and (res_pop >= 4000 or wrk_pop >= 2000 or total_rad >= 30):
            score += 22.0
            sat_badge = "🟢 유치 최우선(공백)"
            reasons.append(f"200m 내 동종 {c200}개(블루오션)")
        elif c200 <= ideal_lim:
            score += 17.0
            sat_badge = "🔵 수요검증(적정)"
            reasons.append(f"200m 내 동종 {c200}개(적정)")
        elif c200 < sat_lim:
            score += 10.0
            sat_badge = "🟡 차별화 필요"
        else:
            score += 2.0
            sat_badge = "🔴 과밀 주의"

        # (d) 업종당 매출 매력도 (최대 10점)
        score += min(10.0, unit_sales / 360.0)

        # 업종 기준 적정 월세 추정 (월매출 × 대분류 임대료부담률 × 층수계수 × 면적보정)
        r_ratio = cfg["rent_to_sales_ratio_by_large"].get(large_cat, 0.09)
        area_mult = max(0.65, min(2.2, (eff_py / 22.0) ** 0.55))
        est_rent_man = max(60, int(round(unit_sales * r_ratio * fl_mult * area_mult)))

        row_obj = {
            "sector": sec,
            "large_cat": large_cat,
            "score": int(round(min(99, score))),
            "status_badge": sat_badge,
            "same_200m": c200,
            "same_radius": crad,
            "est_monthly_sales_man": unit_sales,
            "est_monthly_rent_man": est_rent_man,
            "tag": cand["tag"],
            "reason": " · ".join(reasons[:3]) or cand["tag"],
        }
        if c200 >= sat_lim:
            avoid_list.append({
                "sector": sec,
                "same_200m": c200,
                "same_radius": crad,
                "est_monthly_sales_man": unit_sales,
                "warning": f"반경 200m 내 동종업체 {c200}개({int(eff_radius)}m 내 {crad}개) 밀집 — 출혈 경쟁 우려",
            })
        scored_list.append(row_obj)

    scored_list.sort(key=lambda x: (-x["score"], -x["est_monthly_sales_man"]))
    avoid_list.sort(key=lambda x: (-x["same_200m"], -x["same_radius"]))
    top5 = scored_list[:5]

    # 4. 상가 추정 임대수익 & 목표 수익률별 적정 매입가 산출
    top3_rents = [x["est_monthly_rent_man"] for x in top5[:3]] or [180]
    rent_by_sales = sum(top3_rents) / len(top3_rents)

    # 주변 상업업무용 실거래 격자 월세 데이터가 있으면 40% 가중 교차 보정
    grid_rent_raw = float((comm_realprice_grid or {}).get("avg_rent") or 0.0)
    if grid_rent_raw > 20:
        est_monthly_rent_man = int(round(rent_by_sales * 0.65 + grid_rent_raw * 0.35))
        rent_basis = f"추천 1~3순위 업종 매출·임대부담률(65%) + 인근 상업 실거래 월세(35%, {int(round(grid_rent_raw))}만) 교차 산출"
    else:
        est_monthly_rent_man = int(round(rent_by_sales))
        rent_basis = f"추천 1~3순위 업종 월평균 매출 × 업종 표준 임대료 부담률 ({floor_bucket} · 약 {eff_py:.0f}평{' 추정' if area_assumed else ''})"

    est_deposit_man = est_monthly_rent_man * cfg["deposit_months_commercial"]
    est_annual_rent_man = est_monthly_rent_man * 12
    caps = cfg["commercial_cap_rates"]
    # 적정 매입가(억원) = (연 임대료 / 목표수익률 + 보증금) / 10000
    fair_y55 = round(((est_annual_rent_man / caps["y55"]) + est_deposit_man) / 10000.0, 2)
    fair_y65 = round(((est_annual_rent_man / caps["y65"]) + est_deposit_man) / 10000.0, 2)
    fair_y75 = round(((est_annual_rent_man / caps["y75"]) + est_deposit_man) / 10000.0, 2)

    return {
        "radius_m": int(eff_radius),
        "floor_bucket": floor_bucket,
        "area_py": round(eff_py, 1),
        "area_assumed": area_assumed,
        "market_metrics": {
            "residential_pop": res_pop,
            "workplace_pop": wrk_pop,
            "households": households,
            "pop_per_household": pop_per_hh,
            "single_two_hh_pct": single_two_pct,
            "office_ratio_pct": office_ratio,
            "income_man": income_man,
            "income_display": income_display,
            "avg_floating_250m": avg_fp,
            "weekday_floating_250m": wkday_fp,
            "weekend_floating_250m": wkend_fp,
            "top_age_label": top_age_label,
            "total_stores_200m": total_200,
            "total_stores_radius": total_rad,
            "avg_store_sales_man": avg_store_sales_man,
        },
        "top_recommendations": top5,
        "avoid_saturated": avoid_list[:3],
        "rent_income_estimate": {
            "est_monthly_rent_man": est_monthly_rent_man,
            "est_deposit_man": est_deposit_man,
            "est_annual_rent_man": est_annual_rent_man,
            "fair_price_by_yield": {
                "y55_eok": fair_y55,
                "y65_eok": fair_y65,
                "y75_eok": fair_y75,
            },
            "rent_basis": rent_basis,
        },
    }


def build_residential_valuation_and_rent_analysis(
    property_type: str,
    area_size_py: Optional[float],
    address: str,
    demographics: Dict[str, Any],
    subway_proximity: Dict[str, Any],
    nearby_schools: Dict[str, Any],
    res_realprice_grid: Optional[Dict[str, Any]],
    official_price_tax_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    주택(아파트·다세대·단독·오피스텔) 전용 [임대수익 & 적정 가격 분석] 엔진.
    역세권 · 임대수요 주연령층 · 1인가구 비중 · 전세가율 · 학군(초품아·우수학군)을 종합 반영.
    """
    cfg = RENT_VALUATION_CONFIG
    pt = str(property_type or "아파트")
    eff_py = float(area_size_py or 0.0)
    if eff_py <= 0:
        eff_py = 12.0 if "오피스텔" in pt else (18.0 if ("다세대" in pt or "빌라" in pt) else 25.0)
        area_assumed = True
    else:
        area_assumed = False

    res_pop = int(demographics.get("residential_population") or 0)
    wrk_pop = int(demographics.get("workplace_population") or 0)
    households = max(1, int(demographics.get("households") or max(1, res_pop // 2)))
    pop_per_hh = round(res_pop / households, 2) if res_pop > 0 else 2.25
    single_hh_pct = round(max(18.0, min(68.0, (3.15 - pop_per_hh) * 38.0)), 1)
    top_ages, pct_2030 = _extract_top_ages(demographics.get("age_distribution") or {})
    top_age_label = " · ".join(f"{a[1]}({a[2]}%)" for a in top_ages)

    sub_grade = str((subway_proximity or {}).get("grade") or "비역세권")
    closest_sub = (subway_proximity or {}).get("closest_station") or {}
    sub_desc = (
        f"{closest_sub.get('name', '')}역 ({int(closest_sub.get('distance') or 0)}m · {sub_grade})"
        if closest_sub.get("name") else sub_grade
    )

    elems = (nearby_schools or {}).get("elementary") or []
    elites = (nearby_schools or {}).get("elite_middles") or []
    is_chopooma = bool(elems and int(elems[0].get("distance_m") or 9999) <= 550)
    has_elite = bool(elites)
    school_badge = (
        f"🏆 우수학군 ({elites[0]['name']} {elites[0]['rate']}%)"
        if has_elite else (f"🏫 초품아 ({elems[0]['name']} {elems[0]['distance_m']}m)" if is_chopooma else "일반 학군")
    )

    grid = res_realprice_grid or {}
    sale_py_man = float(grid.get("avg_price_per_pyeong") or 0.0)
    jeonse_py_man = float(grid.get("avg_deposit_per_pyeong") or 0.0)
    jeonse_ratio = float(grid.get("jeonse_ratio") or 0.0)
    grid_rent_man = float(grid.get("avg_rent") or 0.0)
    tx_cnt = int(grid.get("transaction_count") or 0)

    # 시가표준액(공시가격) fallback (실거래 격자가 전혀 없을 때만 공시가격/0.68 역산)
    official_won = float(((official_price_tax_info or {}).get("official_price_won") or 0.0))
    if sale_py_man <= 0 and official_won > 0:
        sale_py_man = (official_won / 0.68) / 10000.0 / max(1.0, eff_py)
        price_source = "공시가격 기반 추정 시세 (인근 실거래 격자 보완)"
    elif sale_py_man > 0:
        price_source = f"인근 실거래 격자 매매 평단가({int(round(sale_py_man)):,}만/평 · {tx_cnt}건)"
    else:
        price_source = "인근 실거래 데이터 부족 (네이버시세분석 교차확인 필요)"

    if jeonse_ratio <= 0 and sale_py_man > 0 and jeonse_py_man > 0:
        jeonse_ratio = round(jeonse_py_man / sale_py_man * 100.0, 1)
    if jeonse_ratio <= 0:
        jeonse_ratio = 68.0 if ("오피스텔" in pt or "다세대" in pt) else 58.0
    if jeonse_py_man <= 0 and sale_py_man > 0:
        jeonse_py_man = sale_py_man * (jeonse_ratio / 100.0)

    income_man, income_display = _estimate_income_man(demographics, address, sale_py_man)

    # 입지 가감 보정 (역세권 · 우수학군 · 초품아 · 고전세가율)
    adj_cfg = cfg["residential_adjustments"]
    adj_factors: List[str] = []
    total_adj = 0.0
    if sub_grade == "초역세권":
        total_adj += adj_cfg["초역세권"]
        adj_factors.append(f"초역세권 +{adj_cfg['초역세권']*100:.1f}%")
    elif sub_grade == "역세권":
        total_adj += adj_cfg["역세권"]
        adj_factors.append(f"역세권 +{adj_cfg['역세권']*100:.1f}%")
    else:
        total_adj += adj_cfg["비역세권"]
        adj_factors.append(f"비역세권 {adj_cfg['비역세권']*100:.1f}%")

    if has_elite:
        total_adj += adj_cfg["우수학군"]
        adj_factors.append(f"우수학군({elites[0]['name']} {elites[0]['rate']}%) +{adj_cfg['우수학군']*100:.1f}%")
    if is_chopooma:
        total_adj += adj_cfg["초품아"]
        adj_factors.append(f"초품아({elems[0]['distance_m']}m) +{adj_cfg['초품아']*100:.1f}%")
    if jeonse_ratio >= 65.0:
        total_adj += adj_cfg["고전세가율"]
        adj_factors.append(f"전세가율({jeonse_ratio:.1f}%) 하방지지 +{adj_cfg['고전세가율']*100:.1f}%")

    total_adj = max(-0.08, min(0.10, total_adj))

    # 적정 매매가 & 경공매 목표 입찰가 밴드
    base_sale_man = sale_py_man * eff_py
    fair_sale_man = base_sale_man * (1.0 + total_adj)
    fair_sale_eok = round(fair_sale_man / 10000.0, 2) if fair_sale_man > 0 else 0.0
    bid_low_eok = round(fair_sale_eok * cfg["residential_bid_ratio_low"], 2) if fair_sale_eok > 0 else 0.0
    bid_high_eok = round(fair_sale_eok * cfg["residential_bid_ratio_high"], 2) if fair_sale_eok > 0 else 0.0
    floor_eok = round(fair_sale_eok * cfg["residential_floor_ratio"], 2) if fair_sale_eok > 0 else 0.0

    # 추정 임대수익 (전세 · 월세 시나리오)
    est_jeonse_man = jeonse_py_man * eff_py * (1.0 + total_adj * 0.5)
    est_jeonse_eok = round(est_jeonse_man / 10000.0, 2) if est_jeonse_man > 0 else 0.0
    conv_rate = cfg["residential_jeonse_to_monthly_rate"]

    if est_jeonse_man > 0:
        # 표준 보증금(전세가의 15%, 최소 1,000만 ~ 최대 5,000만) + 잔액 월세 전환
        est_dep_man = int(round(max(1000, min(5000, est_jeonse_man * 0.15)) / 500.0) * 500)
        rem_man = max(0.0, est_jeonse_man - est_dep_man)
        calc_rent_man = int(round((rem_man * conv_rate) / 12.0))
        if grid_rent_man >= 25:
            est_monthly_rent_man = int(round(calc_rent_man * 0.65 + grid_rent_man * 0.35))
        else:
            est_monthly_rent_man = max(35, calc_rent_man)
    else:
        est_dep_man = 1000
        est_monthly_rent_man = int(round(grid_rent_man)) if grid_rent_man >= 25 else 0

    est_annual_rent_man = est_monthly_rent_man * 12
    # 투자금(적정 매매가 - 보증금) 기준 추정 연 임대수익률
    net_invest_man = max(1000.0, fair_sale_man - est_dep_man) if fair_sale_man > 0 else 0.0
    est_gross_yield_pct = round((est_annual_rent_man / net_invest_man) * 100.0, 2) if net_invest_man > 0 and est_annual_rent_man > 0 else 0.0

    # 주택 추천 임차타깃 & 운용 전략 판정
    if ("오피스텔" in pt or eff_py <= 16 or single_hh_pct >= 42.0 or wrk_pop > res_pop * 0.6) and not has_elite:
        target_tenant = "20~30대 직장인 1~2인 가구 (월세·반전세 회전형 강세)"
        strategy_note = f"1인가구 추정 {single_hh_pct}% · 20~30대 {pct_2030}% · {sub_grade} 입지로 풀옵션 월세 세팅 시 공실 최소화 및 현금흐름 극대화 유리"
    elif has_elite or is_chopooma:
        target_tenant = "30~40대 학부모 가족 실거주·전세 수요 (학세권 하방경직성 최상)"
        strategy_note = f"{school_badge} · {sub_grade} 결합 입지로 학기 전후 전세·매매 수요가 견고하며 장기 시세 방어력 및 갈아타기 환금성 우수"
    else:
        target_tenant = "신혼부부·실속 2~3인 가구 (전월세·실거주 균형형)"
        strategy_note = f"전세가율 {jeonse_ratio:.1f}% · 주연령층 {top_age_label} 기반으로 시세 대비 12~18% 안전마진 낙찰 후 전세 레버리지 또는 단기 매도 병행 유리"

    return {
        "property_type": pt,
        "area_py": round(eff_py, 1),
        "area_assumed": area_assumed,
        "demand_drivers": {
            "subway_grade": sub_grade,
            "subway_desc": sub_desc,
            "top_age_label": top_age_label,
            "pct_20_30s": pct_2030,
            "single_hh_pct": single_hh_pct,
            "pop_per_household": pop_per_hh,
            "jeonse_ratio_pct": round(jeonse_ratio, 1),
            "school_badge": school_badge,
            "has_elite_school": has_elite,
            "is_chopooma": is_chopooma,
            "income_display": income_display,
        },
        "rental_income": {
            "est_jeonse_eok": est_jeonse_eok,
            "est_deposit_man": est_dep_man,
            "est_monthly_rent_man": est_monthly_rent_man,
            "est_annual_rent_man": est_annual_rent_man,
            "est_gross_yield_pct": est_gross_yield_pct,
            "conversion_rate_pct": round(conv_rate * 100.0, 1),
        },
        "fair_valuation": {
            "fair_price_eok": fair_sale_eok,
            "fair_price_per_py_man": int(round(fair_sale_man / max(1.0, eff_py))) if fair_sale_man > 0 else 0,
            "target_bid_low_eok": bid_low_eok,
            "target_bid_high_eok": bid_high_eok,
            "conservative_floor_eok": floor_eok,
            "total_adj_pct": round(total_adj * 100.0, 1),
            "adjustment_factors": adj_factors,
            "price_source": price_source,
        },
        "target_tenant": target_tenant,
        "strategy_note": strategy_note,
    }
