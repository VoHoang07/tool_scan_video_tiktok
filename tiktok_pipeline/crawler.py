import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np
import requests
from curl_cffi import requests as creq

from .downloader import DESKTOP_UA, MOBILE_UA, VideoDownloader, fetch_douyin_guest_cookies
from .transcriber import AudioTranscriber
from .translator import SubtitleTranslator, has_vietnamese_diacritics
from .utils import ensure_ffmpeg, get_media_duration, logger

# Danh sách secUid đã xác thực của các kênh mẫu TikTok Việt Nam để lấy toàn bộ video trong kênh nhanh & ổn định
KNOWN_TIKTOK_SEC_UIDS: Dict[str, str] = {
    "tieutin2000": "MS4wLjABAAAA-Y_-TBoSi0NUFHqpwFuyTPQt39asURmANBKFqyTCadKT-3M-jodB5MjzzbdTYGzX",
    "bongcucaudio04": "MS4wLjABAAAAqSs8aGN8ETXmcCXpTo7AZiIonC-dik61DFmCCCx66xgx2NX_ZOvxxvMo4mvPgvN9",
    "gamukbangaudio": "MS4wLjABAAAAPt-iDeD6kthXgmvw0VkX1-MgxNpCiufkg76FrDaV7X32bCJbknhURTwN7jnu85vd",
    "soo.bin.0": "MS4wLjABAAAAQh7XRDDEot4ykqX8F1t_xyk9TtP5YpW-D9rn62AZQsrj-A1SV2pFYxd_bRYWXrgN",
    "kimvuongaudio": "MS4wLjABAAAA4s5GyBKAnFNMKQTJrhnxi02DP_u2kd7ZenxE0SNTkU9w55Y2451cVC8PWqAdTaeB",
    "funny.gau": "MS4wLjABAAAAnW9ZCoNMK0ic5TlzeWu_kIBGZNb8_z3gJMQ0PtjqIbc5KzvVKr5QGX8pwbCWAoQg",
}

KNOWN_VIETNAMESE_HANDLES = {
    "tieutin2000",
    "bongcucaudio04",
    "gamukbangaudio",
    "soo.bin.0",
    "kimvuongaudio",
    "funny.gau",
}

# Ngưỡng lượt xem (Views) và lượt thích (Likes) tối thiểu để chỉ lấy video viral view cao (Trung Quốc & Việt Nam)
MIN_HIGH_VIEW_PLAY_COUNT_TIKTOK = 100_000
MIN_HIGH_VIEW_LIKES_TIKTOK = 5_000
MIN_HIGH_VIEW_LIKES_DOUYIN = 10_000

# ==============================================================================
# CẤU HÌNH 4 PROFILE KÊNH TIKTOK CHUYÊN BIỆT (CHỈ LẤY VIDEO TRUNG QUỐC & VIỆT NAM VIEW CAO)
# ==============================================================================
CHANNEL_PROFILES: Dict[str, Dict[str, Any]] = {
    "channel_1_ai_animation": {
        "channel_id": "1",
        "profile_key": "channel_1_ai_animation",
        "folder_name": "video_AI_hay",
        "description": "AI Hoạt họa, Thú cưng thành tinh, Phim ngắn AI chữa lành (Trung - Việt view cao)",
        "seed_video_urls": [
            "https://v.douyin.com/Mr4JFtYJ-lg/",
            "https://v.douyin.com/KhnOwGH99QQ/",
            "https://www.douyin.com/video/7686077455564988992",  # 努力的喵喵酱 - 快乐小青蛙之山丁子大作战
            "https://www.douyin.com/video/7691766718599295080",  # 努力的喵喵酱 - 快乐小青蛙之小青蛇惹大祸
            "https://www.douyin.com/video/7665616691048598799",  # 一瞬好长 - Ai剧丨《地海》第一集
            "https://www.douyin.com/video/7684239577346739456",  # 一瞬好长 - Ai剧丨《地海》第十九集
            "https://www.douyin.com/video/7697440750308429098",  # 一瞬好长 - Ai剧丨《地海》第二十集
            "https://www.douyin.com/video/7698223650570276134",  # 一瞬好长 - Ai剧丨《地海》第二十一集
            "https://v.douyin.com/5PXz62pKn0s/",
            "https://v.douyin.com/RrMNQy7NBa0/",
        ],
        "seed_channels": [],
        "douyin_keywords": [
            "AI动画短片",
            "萌宠成精",
            "动物大逃亡",
            "克苏鲁AI",
            "AI短剧",
            "治愈系动漫",
        ],
        "tiktok_keywords": [
            "#hoathinhai",
            "#phimnganai",
            "#ai动画",
            "#ai短剧",
            "#ai萌宠",
            "#ai动漫",
        ],
        "tiktok_challenge_ids": [
            "7215824929186004998",  # #hoathinhai (110M views VN)
            "7329916616232140801",  # #phimnganai (23M views VN)
            "7171274051875242010",  # #ai动画 (159M views CN)
            "7348490384151937025",  # #ai短剧 (30.7M views CN)
            "7463480141252034582",  # #ai萌宠 (94.3M views CN)
            "7167589236522024986",  # #ai动漫 (21M views CN)
        ],
        "douyin_challenge_ids": [
            "1625956003624974",  # #地海 (Trọn bộ tập phim ngắn AI 《地海》 của kênh 一瞬好长)
            "1674607865397325",  # #萌宠出道计划 (Kênh @李梦 - 臭可可的洗澡日)
            "1684216673933320",  # #ai动漫 (Kênh 努力的喵喵酱 - 快乐小青蛙)
            "1682091371105293",  # #AI短剧 (Phim ngắn AI)
            "1606571520286788",  # #克苏鲁 (Kịch bản AI kỳ ảo)
            "1551203555277826",  # #治愈系 (Kênh 黄灰红 - 小咪重阳回村看奶奶)
            "1562727459956738",  # #猫咪 (Mèo AI chữa lành)
            "7481095278095763519",  # #AI动画 / #AI动画短片
            "1767586789604366",  # #动漫解说 / #治愈系动漫
            "1592197408664647",  # #有声漫画 / #AI短剧
            "1578523164433422",  # #治愈 / #治愈系动漫
        ],
        "multi_platform_keywords": [
            "AI动画短片 治愈 #shorts",
            "萌宠成精 AI短剧 #shorts",
            "hoạt hình AI mèo dễ thương #shorts",
            "phim ngắn AI chữa lành #shorts",
        ],
    },
    "channel_2_life_comedy": {
        "channel_id": "2",
        "profile_key": "channel_2_life_comedy",
        "folder_name": "baby_AI",
        "description": "Chuyên biệt 100% Em bé AI hài hước (AI萌娃 / 小胖大胖 / 大头菠萝 / 巨婴宝宝 / 萌娃搞笑日常) đúng chuẩn các video Baby đã đăng trên kênh",
        "seed_video_urls": [
            "https://www.tiktok.com/@funybaby199/video/7632736494406438162",  # #萌娃搞笑日常 - 老师来家访啦！ (1.02M views)
            "https://www.tiktok.com/@andy76243/video/7675742941222178055",  # #萌娃搞笑日常 - 老板到底亏了还是赚了 (287k views)
            "https://www.tiktok.com/@andy76243/video/7653335234007551239",  # #语出惊人的熊孩子 - 小胖啊！终于聪明了一回 (196k views)
            "https://www.tiktok.com/@andy76243/video/7661968290692107528",  # #萌娃搞笑日常 - 大胖：我还是太年轻了 (90k views)
            "https://www.tiktok.com/@andy76243/video/7668708297821670663",  # #AI萌娃 - 男人为什么要做家务？听听小胖怎么说 (287k views)
            "https://www.tiktok.com/@andy76243/video/7668157404000931079",  # #语出惊人的熊孩子 #萌娃搞笑日常 (408k views)
            "https://www.tiktok.com/@andy76243/video/7656683365013179655",  # #语出惊人的熊孩子 - 老妈，你可长点心吧 (55k views)
            "https://www.tiktok.com/@andy76243/video/7661486125428559112",  # #萌娃搞笑日常 #语出惊人的熊孩子 - 小胖啊！天天上当 (50k views)
            "https://www.tiktok.com/@jean131419/video/7691101883590544660",  # #萌娃搞笑日常 #萌娃驚人語錄 (255k views)
            "https://www.tiktok.com/@jean131419/video/7682559297057819924",  # #萌娃驚人語錄 #萌娃搞笑日常 (225k views)
            "https://www.tiktok.com/@jean131419/video/7678350894982860053",  # #萌娃驚人語錄 #萌娃搞笑日常 (212k views)
            "https://www.tiktok.com/@jean131419/video/7671865233484320021",  # #萌娃搞笑日常 (193k views)
            "https://www.tiktok.com/@lin_cen_ling/video/7684069833423752455",  # #萌娃搞笑日常 #大牙顽顽崽 (406k views)
            "https://www.tiktok.com/@lin_cen_ling/video/7689463489458490631",  # #萌娃搞笑日常 #人类幼崽 (183k views)
            "https://www.tiktok.com/@waikityaw/video/7684687724355538197",  # #可爱小孩 #AI萌娃 (360k views)
            "https://www.tiktok.com/@waikityaw/video/7689808702488055060",  # #AI萌娃 #卯卯 (231k views)
            "https://www.douyin.com/video/7653148698738335945",  # #大头菠萝 - 巨婴宝宝的烤肠差一点被小老鼠偷走
            "https://www.douyin.com/video/7640576010862205938",  # #大头菠萝 - 迷你妈妈为了摘野果差一点被螳螂抓住吃掉
            "https://www.douyin.com/video/7649090399869777051",  # #大头菠萝 - 迷你妈妈差一点被癞蛤蟆吃掉
            "https://www.douyin.com/video/7659099729062903625",  # #大头菠萝 - 巨婴宝宝和迷你妈妈抢电视遥控器
            "https://www.douyin.com/video/7254524593694608651",  # #人类幼崽 #萌娃 - 忘了喝孟婆汤了？
        ],
        "seed_channels": [
            "andy76243",
            "funybaby199",
            "jean131419",
            "lin_cen_ling",
        ],
        "douyin_keywords": [
            "AI萌娃",
            "大头菠萝",
            "巨婴宝宝",
            "萌娃搞笑日常",
            "人类幼崽",
        ],
        "tiktok_keywords": [
            "#ai萌娃",
            "#萌娃搞笑日常",
            "#语出惊人的熊孩子",
            "#人类幼崽有多可爱",
            "#人类幼崽",
        ],
        "tiktok_challenge_ids": [
            "7236712553568976902",  # #ai萌娃 (16.4M views CN AI Baby)
            "1678587005908993",  # #萌娃搞笑日常 (518M views CN Baby Comedy)
            "7242345830019072005",  # #语出惊人的熊孩子 (375M views CN Funny Kid Dialogue)
            "7035311318714449925",  # #人类幼崽有多可爱 (17.9M views CN)
            "1682665615870977",  # #人类幼崽 (1.6B views CN Cute Kids)
        ],
        "douyin_challenge_ids": [
            "1631527180822535",  # #大头菠萝 (Series AI Baby bé Dứa / 迷你妈妈 巨婴宝宝)
            "1619206220311555",  # #巨婴宝宝 (Series em bé AI khổng lồ hài hước)
            "1560480383202305",  # #萌娃 (Chủ đề em bé đáng yêu triệu tim trên Douyin)
            "1588769457994759",  # #熊孩子搞笑日常 (Các pha đối đáp hài hước của trẻ nhỏ)
        ],
        "multi_platform_keywords": [],
    },
    "channel_3_novel_drama": {
        "channel_id": "3",
        "profile_key": "channel_3_novel_drama",
        "folder_name": "audio_dem_khuyen",
        "description": "Truyện Audio Đêm Khuya Việt Nam (Nền ASMR/Chữa lành + Giọng kể chuyện cuốn hút chuẩn motip Bông Cúc / Tiểu Tín)",
        "seed_video_urls": [
            "https://www.tiktok.com/@bongcucaudio04/video/7698263475457592596",  # Bông cúc số 10 (2.0M views)
            "https://www.tiktok.com/@tieutin2000/video/7699432430851116309",  # Zin Audio Số 125 (752K views)
            "https://www.tiktok.com/@tieutin2000/video/7696730565881515282",  # Zin Audio Số 117 (725K views)
            "https://www.tiktok.com/@tieutin2000/video/7692989950672768263",  # Zin Audio Số 106 (526K views)
            "https://www.tiktok.com/@tieutin2000/video/7695990805097401618",  # Zin Audio Số 114 (437K views)
            "https://www.tiktok.com/@tieutin2000/video/7700410390563327253",  # Zin Audio Số 127 (377K views)
            "https://www.tiktok.com/@tieutin2000/video/7698594900329221397",  # Zin Audio Số 122 (225K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7697778349690670357",  # Bông cúc số 119 (17.9K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7700057407061331220",  # Bông cúc số 144 (16.7K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7700149454669843732",  # Bông cúc số 70 (14.1K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7693489202012425493",  # Bông cúc số 132 (12.5K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7700254944028364052",  # Bông cúc số 110 (8.3K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7697638039421455637",  # Bông cúc số 137 (7.5K views)
            "https://www.tiktok.com/@bongcucaudio04/video/7700764387950300436",  # Bông cúc số 145 (6.8K views)
        ],
        "seed_channels": [
            "bongcucaudio04",
            "tieutin2000",
            "gamukbangaudio",
            "soo.bin.0",
        ],
        "douyin_keywords": [],
        "tiktok_keywords": [
            "#truyenaudio",
            "#kechuyendemkhuya",
            "#truyenaudiofull",
            "#zinaudio",
        ],
        "tiktok_challenge_ids": [
            "1663304971287554",  # #truyenaudio (26.2B views VN)
            "1660070617826305",  # #kechuyendemkhuya (1.11B views VN)
        ],
        "douyin_challenge_ids": [],
        "multi_platform_keywords": [],
    },
    "channel_4_ai_cultivation": {
        "channel_id": "4",
        "profile_key": "channel_4_ai_cultivation",
        "folder_name": "tu_chan_gioi",
        "description": "AI Tu tiên, Tiên nghịch, Huyền huyễn, Hoạt hình 3D Tu chân (Trung - Việt view cao)",
        "seed_video_urls": [
            "https://www.tiktok.com/@kimvuongaudio/video/7650380932804906261",
            "https://www.tiktok.com/@funny.gau/video/7683492499272273173",
        ],
        "seed_channels": [
            "kimvuongaudio",
            "funny.gau",
        ],
        "douyin_keywords": [
            "AI修仙",
            "修仙小说推文",
            "玄幻修真短剧",
            "宗门大比",
            "无敌修仙",
            "修真洪荒",
        ],
        "tiktok_keywords": [
            "#tiennghich",
            "#tienhiep",
            "#huyenhuyen",
            "#hoathinh3d",
            "#修仙",
            "#修仙动画",
        ],
        "tiktok_challenge_ids": [
            "1689924968983554",  # #tiennghich (3.85B views VN)
            "1637461312204801",  # #tienhiep (803M views VN)
            "57569679",  # #huyenhuyen (466M views VN)
            "1659158692304898",  # #hoathinh3d (9.6B views VN)
            "1571938920820737",  # #修仙 (120M views CN)
            "7074136725626290177",  # #修仙动画 (13.7M views CN)
        ],
        "douyin_challenge_ids": [
            "1571938920820737",  # #修仙 (Tu tiên chính thống / Tiên hiệp)
            "1618717699338407",  # #师尊 (Sư tôn / Tông môn đại tỷ)
            "1610102238337037",  # #古风意境 (Cổ phong tiên hiệp / Hồng hoang)
            "1707580528615437",  # #仙尊语录 / #AI修仙 / #无敌修仙
            "1588303515058184",  # #有声小说 / #修仙小说推文
        ],
        "is_funnel_satellite": False,
        "multi_platform_keywords": ["修仙动画 #shorts", "玄幻修真 #shorts", "hoat hinh tu tien 3d #shorts"],
    },
    "channel_5_home_gadgets": {
        "channel_id": "5",
        "profile_key": "channel_5_home_gadgets",
        "folder_name": "meo_vat_gia_dinh",
        "description": "Mẹo vặt nhà cửa, Đồ gia dụng thông minh & Tiện ích bếp siêu lượt mua (Phễu chủ lực #2)",
        "is_funnel_satellite": True,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "生活小妙招",
            "居家好物",
            "厨房神器",
            "家务清洁妙招",
            "收纳整理技巧",
            "家庭实用小技巧",
            "省钱妙招",
            "居家生活小窍门",
        ],
        "tiktok_keywords": [
            "#meovatcuocsong",
            "#meovathay",
            "#meovatgiadinh",
            "#生活小妙招",
            "#居家好物",
        ],
        "tiktok_challenge_ids": [
            "1660403041677313",  # #meovatcuocsong (5.34B views VN)
            "1645632001250306",  # #meovathay (847M views VN)
            "1662783472139265",  # #meovatgiadinh (673M views VN)
            "1575869312433229",  # #生活小妙招 (1.84B views CN)
            "1673181615750145",  # #居家好物 (790M views CN)
        ],
        "douyin_challenge_ids": [
            "1563911653590017",  # #生活小妙招
            "1587096126305293",  # #居家好物
            "1604684781228040",  # #厨房好物
            "1598744281885704",  # #清洁小妙招
        ],
        "multi_platform_keywords": [],
    },
    "channel_6_health_wellness": {
        "channel_id": "6",
        "profile_key": "channel_6_health_wellness",
        "folder_name": "suc_khoe_duong_sinh",
        "description": "Sức khỏe chủ động, Mẹo dưỡng sinh & Thói quen sống khỏe (Phễu chủ lực #3)",
        "is_funnel_satellite": True,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "健康科普动画",
            "养生小知识",
            "中医养生科普",
            "身体发出的求救信号",
            "睡眠健康科普",
            "护肝养胃小知识",
            "长寿健康习惯",
        ],
        "tiktok_keywords": [
            "#suckhoe",
            "#duongsinh",
            "#suckhoemoingay",
            "#养生",
            "#健康科普",
        ],
        "tiktok_challenge_ids": [
            "756000",            # #suckhoe (41.18B views VN)
            "1652852414091265",  # #duongsinh (1.52B views VN)
            "1646816808364033",  # #suckhoemoingay (318M views VN)
            "1570642784531457",  # #养生 (959M views CN)
            "1678240367291394",  # #健康科普 (234M views CN)
        ],
        "douyin_challenge_ids": [
            "1581016448807950",  # #健康科普
            "1565067847064578",  # #养生
            "1642088663177227",  # #涨知识
        ],
        "multi_platform_keywords": [],
    },
    "channel_7_women_eq": {
        "channel_id": "7",
        "profile_key": "channel_7_women_eq",
        "folder_name": "phu_nu_khi_chat",
        "description": "Tâm lý hôn nhân, Phụ nữ khí chất & EQ giao tiếp tinh tế (Phễu chủ lực #4)",
        "is_funnel_satellite": True,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "女性成长智慧",
            "婚姻心理真相",
            "高情商女人说话技巧",
            "夫妻相处之道",
            "清醒女性语录",
            "情感心理沙盘",
            "人性心理博弈",
        ],
        "tiktok_keywords": [
            "#tamlyhoc",
            "#phunukhichat",
            "#phunuthoidai",
            "#情感共鸣",
            "#女性成长",
        ],
        "tiktok_challenge_ids": [
            "1652158069384194",  # #tamlyhoc (5.12B views VN)
            "1678713296165889",  # #情感共鸣 (5.00B views CN)
            "1650610425570306",  # #phunukhichat (1.78B views VN)
            "1673655572953089",  # #女性成长 (288M views CN)
            "1661117116980225",  # #phunuthoidai (134M views VN)
        ],
        "douyin_challenge_ids": [
            "1572618705886286",  # #情感
            "1638200962944004",  # #情感文案
            "1626065775068173",  # #总有一句话戳心
        ],
        "multi_platform_keywords": [],
    },
    "channel_8_food_snacks": {
        "channel_id": "8",
        "profile_key": "channel_8_food_snacks",
        "folder_name": "an_vat_moi_ngay",
        "description": "Ẩm thực đường phố, Công thức nấu ăn nhanh & Đồ ăn vặt siêu lượt mua trên TikTok Shop",
        "is_funnel_satellite": False,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "美食教程",
            "懒人美食做法",
            "夜宵零食推荐",
            "街边小吃美食",
            "家常菜简单好看",
            "解馋小零食",
            "下饭菜教程",
            "空气炸锅美食",
        ],
        "tiktok_keywords": [
            "#anvat",
            "#monngonmoingay",
            "#congthucnauan",
            "#美食教程",
            "#家常菜",
        ],
        "tiktok_challenge_ids": [
            "73070727",          # #anvat (36.16B views VN)
            "1599341507576834",  # #monngonmoingay (22.28B views VN)
            "1619008055487489",  # #美食教程 (1.99B views CN)
            "82263458",          # #家常菜 (1.73B views CN)
            "1632604172898322",  # #congthucnauan (1.31B views VN)
        ],
        "douyin_challenge_ids": [
            "1562354443487233",  # #美食教程
            "1581349746155533",  # #家常菜
            "1598038834225159",  # #零食推荐
        ],
        "multi_platform_keywords": [],
    },
    "channel_9_smart_parenting": {
        "channel_id": "9",
        "profile_key": "channel_9_smart_parenting",
        "folder_name": "nuoi_con_eq",
        "description": "Nuôi dạy con thông minh, Phát triển EQ cho bé & Tâm lý mẹ và bé",
        "is_funnel_satellite": False,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "育儿动画科普",
            "儿童情商教育",
            "聪明妈妈带娃技巧",
            "家庭教育故事",
            "孩子坏习惯怎么引导",
            "绘本故事育儿",
            "父母说话方式决定孩子未来",
        ],
        "tiktok_keywords": [
            "#mevabe",
            "#daycon",
            "#nuoiconthongminh",
            "#家庭教育",
            "#育儿经验分享",
        ],
        "tiktok_challenge_ids": [
            "1618177115579394",  # #mevabe (37.85B views VN)
            "674427",            # #daycon (3.64B views VN)
            "1638274041241602",  # #家庭教育 (445M views CN)
            "1662567851674626",  # #nuoiconthongminh (243M views VN)
            "1672431522627586",  # #育儿经验分享 (65M views CN)
        ],
        "douyin_challenge_ids": [
            "1639642543618055",
            "1576122662289438",
            "1618466015647748",
        ],
        "multi_platform_keywords": [],
    },
    "channel_10_tech_gadgets": {
        "channel_id": "10",
        "profile_key": "channel_10_tech_gadgets",
        "folder_name": "phu_kien_tien_ich",
        "description": "Mẹo điện thoại, Phụ kiện công nghệ giá rẻ & Đồ tiện ích thông minh siêu lượt mua",
        "is_funnel_satellite": False,
        "seed_video_urls": [],
        "seed_channels": [],
        "douyin_keywords": [
            "数码好物推荐",
            "手机实用小技巧",
            "桌面好物分享",
            "黑科技小物件",
            "平价数码配件",
            "充电宝数据线测评",
            "苹果安卓隐藏功能",
        ],
        "tiktok_keywords": [
            "#phukiendienthoai",
            "#docongnghe",
            "#meodienthoai",
            "#手机技巧",
            "#数码好物",
        ],
        "tiktok_challenge_ids": [
            "1609766804439042",     # #phukiendienthoai (4.09B views VN)
            "1661588972333057",     # #docongnghe (824M views VN)
            "1664209978267650",     # #meodienthoai (152M views VN)
            "1577137997973533",     # #手机技巧 (35.7M views CN)
            "7067500373983887406",  # #数码好物 (3.9M views CN)
        ],
        "douyin_challenge_ids": [
            "1587096126305293",
            "1604684781228040",
        ],
        "multi_platform_keywords": [],
    },
    "channel_11_pet_comedy": {
        "channel_id": "11",
        "profile_key": "channel_11_pet_comedy",
        "folder_name": "thu_cung_vui_nhon",
        "description": "Thú cưng hài hước & Chó mèo lém lỉnh đời thật triệu view (Kênh số 3 trên Facebook Reels & YouTube Shorts)",
        "is_funnel_satellite": False,
        "seed_video_urls": [],
        "seed_channels": [
            "thucunghaihuoc.vn",
            "meohaihuoc.official",
            "chomeodangyeu",
            "bosslay.official",
        ],
        "douyin_keywords": [
            "萌宠搞笑日常",
            "猫咪搞笑视频",
            "狗狗成精了",
            "宠物配音搞笑",
            "猫咪迷惑行为",
            "搞笑宠物合集",
            "会说话的猫狗",
        ],
        "tiktok_keywords": [
            "#thucunghaihuoc",
            "#meohaihuoc",
            "#chomeodangyeu",
            "#bosslay",
            "#thucungcute",
            "#萌宠搞笑",
            "#猫咪搞笑",
        ],
        "tiktok_challenge_ids": [
            "1674607865397325",  # #萌宠出道计划
            "1562727459956738",  # #猫咪
            "1634934865901569",
        ],
        "douyin_challenge_ids": [
            "1674607865397325",  # #萌宠出道计划
            "1562727459956738",  # #猫咪
            "1558052884817921",  # #萌宠
            "1589012345678901",
        ],
        "multi_platform_keywords": [
            "萌宠搞笑 猫咪 #shorts",
            "狗狗搞笑日常 #shorts",
            "thú cưng hài hước chó mèo #shorts",
            "mèo hài hước đáng yêu #shorts",
        ],
    },
}

CHANNEL_ALIASES: Dict[str, str] = {
    "1": "channel_1_ai_animation",
    "channel_1": "channel_1_ai_animation",
    "video_ai_hay": "channel_1_ai_animation",
    "video_AI_hay": "channel_1_ai_animation",
    "channel_1_ai_animation": "channel_1_ai_animation",
    "2": "channel_2_life_comedy",
    "channel_2": "channel_2_life_comedy",
    "baby_ai": "channel_2_life_comedy",
    "baby_AI": "channel_2_life_comedy",
    "channel_2_life_comedy": "channel_2_life_comedy",
    "3": "channel_3_novel_drama",
    "channel_3": "channel_3_novel_drama",
    "audio_dem_khuyen": "channel_3_novel_drama",
    "channel_3_novel_drama": "channel_3_novel_drama",
    "4": "channel_4_ai_cultivation",
    "channel_4": "channel_4_ai_cultivation",
    "tu_chan_gioi": "channel_4_ai_cultivation",
    "channel_4_ai_cultivation": "channel_4_ai_cultivation",
    "5": "channel_5_home_gadgets",
    "channel_5": "channel_5_home_gadgets",
    "meo_vat_gia_dinh": "channel_5_home_gadgets",
    "channel_5_home_gadgets": "channel_5_home_gadgets",
    "6": "channel_6_health_wellness",
    "channel_6": "channel_6_health_wellness",
    "suc_khoe_duong_sinh": "channel_6_health_wellness",
    "channel_6_health_wellness": "channel_6_health_wellness",
    "7": "channel_7_women_eq",
    "channel_7": "channel_7_women_eq",
    "phu_nu_khi_chat": "channel_7_women_eq",
    "channel_7_women_eq": "channel_7_women_eq",
    "8": "channel_8_food_snacks",
    "channel_8": "channel_8_food_snacks",
    "an_vat_moi_ngay": "channel_8_food_snacks",
    "bai_hoc_kinh_doanh": "channel_8_food_snacks",
    "channel_8_food_snacks": "channel_8_food_snacks",
    "channel_8_business_mindset": "channel_8_food_snacks",
    "9": "channel_9_smart_parenting",
    "channel_9": "channel_9_smart_parenting",
    "nuoi_con_eq": "channel_9_smart_parenting",
    "channel_9_smart_parenting": "channel_9_smart_parenting",
    "10": "channel_10_tech_gadgets",
    "channel_10": "channel_10_tech_gadgets",
    "phu_kien_tien_ich": "channel_10_tech_gadgets",
    "muu_luoc_nhan_sinh": "channel_10_tech_gadgets",
    "channel_10_tech_gadgets": "channel_10_tech_gadgets",
    "channel_10_ancient_wisdom": "channel_10_tech_gadgets",
    "11": "channel_11_pet_comedy",
    "channel_11": "channel_11_pet_comedy",
    "thu_cung_vui_nhon": "channel_11_pet_comedy",
    "channel_11_pet_comedy": "channel_11_pet_comedy",
}

LEGACY_CHANNEL_FOLDER_MAP: Dict[str, str] = {
    "channel_1": "video_AI_hay",
    "channel_2": "baby_AI",
    "channel_3": "audio_dem_khuyen",
    "channel_4": "tu_chan_gioi",
    "channel_5": "meo_vat_gia_dinh",
    "channel_6": "suc_khoe_duong_sinh",
    "channel_7": "phu_nu_khi_chat",
    "channel_8": "an_vat_moi_ngay",
    "channel_9": "nuoi_con_eq",
    "channel_10": "phu_kien_tien_ich",
    "channel_11": "thu_cung_vui_nhon",
    "video_ai_hay": "video_AI_hay",
    "video_AI_hay": "video_AI_hay",
    "baby_ai": "baby_AI",
    "baby_AI": "baby_AI",
    "audio_dem_khuyen": "audio_dem_khuyen",
    "tu_chan_gioi": "tu_chan_gioi",
    "meo_vat_gia_dinh": "meo_vat_gia_dinh",
    "suc_khoe_duong_sinh": "suc_khoe_duong_sinh",
    "phu_nu_khi_chat": "phu_nu_khi_chat",
    "an_vat_moi_ngay": "an_vat_moi_ngay",
    "bai_hoc_kinh_doanh": "an_vat_moi_ngay",
    "nuoi_con_eq": "nuoi_con_eq",
    "phu_kien_tien_ich": "phu_kien_tien_ich",
    "muu_luoc_nhan_sinh": "phu_kien_tien_ich",
    "thu_cung_vui_nhon": "thu_cung_vui_nhon",
}

# Danh sách chủ đề kể chuyện chuẩn trên Douyin & Challenge IDs tương ứng
DOUYIN_STORY_GENRES: Dict[str, List[str]] = {
    "情感故事": [
        "1571371300932626",  # #这是一个悲伤的故事
        "1572618705886286",  # #情感
        "1638200962944004",  # #情感文案
        "1567586472199170",  # #情感视频
        "1590199429695495",  # #泪点低的人别看
        "1608558450231304",  # #意难平
    ],
    "睡前故事": [
        "1578523164433422",  # #治愈
        "1566159894075394",  # #配音
        "1571371300932626",  # #这是一个悲伤的故事
        "1767587183750168",  # #情感语录
    ],
    "讲故事": [
        "1567291448659969",  # #讲故事
        "1574288256850958",  # #意想不到的结局
        "1571371300932626",  # #这是一个悲伤的故事
        "1583473234973709",  # #剧情
        "1566159894075394",  # #配音
    ],
    "有声书": [
        "1588303515058184",  # #有声小说 / #有声书
        "1566159894075394",  # #配音
        "1739149071728643",  # #配音木成
        "1707580528615437",  # #仙尊语录
        "1767587183750168",  # #情感语录
    ],
    "文案": [
        "1658420629774343",  # #文案
        "1638200962944004",  # #情感文案
        "1767587183750168",  # #情感语录
        "1626065775068173",  # #总有一句话戳心
    ],
    # Từ khóa thuộc Kênh 1 (AI Animation)
    "AI动画短片": ["7481095278095763519", "1767586789604366", "1549679016708097"],
    "萌宠成精": ["7481095278095763519", "1578523164433422", "1674607865397325"],
    "动物大逃亡": ["7481095278095763519", "1583473234973709", "1684216673933320"],
    "克苏鲁AI": ["1625956003624974", "1606571520286788", "7481095278095763519"],
    "AI短剧": ["1682091371105293", "7481095278095763519", "1592197408664647"],
    "治愈系动漫": ["1578523164433422", "1767586789604366", "1551203555277826"],
    # Từ khóa thuộc Kênh 2 (Baby AI / Em bé hài hước Trung - Việt)
    "大头菠萝": ["1631527180822535", "1619206220311555", "1618466015647748"],
    "AI萌娃": ["1631527180822535", "1619206220311555", "1560480383202305"],
    "巨婴宝宝": ["1619206220311555", "1631527180822535", "1632017292199939"],
    "萌娃搞笑日常": ["1560480383202305", "1588769457994759", "1618466015647748"],
    "人类幼崽": ["1560480383202305", "1607861792729096", "1639642543618055"],
    "熊孩子搞笑日常": ["1588769457994759", "1607861792729096", "1560480383202305"],
    "一人带娃日常": ["1618466015647748", "1639642543618055", "1576122662289438"],
    # Từ khóa thuộc Kênh 3 (Novel Drama)
    "小说推文": ["1597005944409102", "1765126573358095", "1636581556231175"],
    "重生文": ["1593525576614915", "1597005944409102", "1765126573358095"],
    "霸总短": ["1597091696349188", "1597005944409102", "1765126573358095"],
    "反转爽文": ["1636581556231175", "1765126573358095", "1597005944409102"],
    "有声书高能片段": ["1588303515058184", "1597005944409102", "1636581556231175"],
    # Từ khóa thuộc Kênh 4 (AI Cultivation)
    "AI修仙": ["1571938920820737", "1707580528615437", "1618717699338407"],
    "修仙小说推文": ["1571938920820737", "1588303515058184", "1597005944409102"],
    "玄幻修真短剧": ["1571938920820737", "1618717699338407", "1707580528615437"],
    "宗门大比": ["1571938920820737", "1618717699338407", "1610102238337037"],
    "无敌修仙": ["1571938920820737", "1707580528615437", "1610102238337037"],
    "修真洪荒": ["1571938920820737", "1610102238337037", "1707580528615437"],
}

# Danh sách chủ đề chuẩn trên TikTok (Chỉ dùng từ khóa Trung Quốc & Việt Nam)
TIKTOK_STORY_GENRES: Dict[str, List[str]] = {
    "hoathinhai": ["hoathinhai", "phimnganai", "ai动画", "ai短剧", "ai萌宠"],
    "phimnganai": ["phimnganai", "hoathinhai", "ai动画", "ai短剧"],
    "embehaihuoc": ["ai萌娃", "萌娃搞笑日常", "人类幼崽", "embehaihuoc", "embecute", "embedangyeu"],
    "baby_ai": ["ai萌娃", "萌娃搞笑日常", "人类幼崽", "语出惊人的熊孩子", "embehaihuoc", "embecute"],
    "truyenaudio": ["truyenaudio", "kechuyendemkhuya", "ngontinh", "trongsinh", "小说推文"],
    "ngontinh": ["ngontinh", "truyenaudio", "kechuyendemkhuya", "trongsinh"],
    "tutien": ["tiennghich", "tienhiep", "huyenhuyen", "hoathinh3d", "修仙"],
    "tienhiep": ["tienhiep", "tiennghich", "huyenhuyen", "hoathinh3d", "修仙"],
}

# Từ khóa nhận diện nhạc thương mại / EDM / Remix / Nhảy nhót không thoại cần loại bỏ
MUSIC_BLACKLIST_KEYWORDS = (
    "remix",
    "dj ",
    "dj-",
    "dj版",
    "(dj",
    "edm",
    "dance",
    "sped up",
    "slowed",
    "reverb",
    "instrumental",
    "karaoke",
    "official video",
    "official music",
    "choreography",
    "beat ",
    "bgm",
    "纯音乐",
    "伴奏",
    "慢摇",
    "蹦迪",
    "手势舞",
    "跳舞",
)

# Blacklist loại trừ video bán hàng trực tiếp, livestream, quảng cáo, ảnh tĩnh
CONTENT_BLACKLIST_DOUYIN = (
    "带货",
    "直播",
    "广告",
    "购物车",
    "小黄车",
    "秒杀",
    "清仓",
    "福利",
    "短视频运营",
    "自媒体创业",
    "引流",
    "变现",
    "仙侠手游",
    "手游推荐",
    "图文",
    "静态壁纸",
    "照片合集",
    "穿搭",
    "写真",
)

CONTENT_BLACKLIST_TIKTOK = (
    "#ad",
    "#haul",
    "#grwm",
    "#sponsored",
    "#commission",
    "#unboxing",
    "link in bio",
    "shop now",
    "paid partnership",
    "livestream",
    "#slideshow",
    "#photomode",
)

# Từ khóa nhận diện âm thanh gốc (Chỉ giữ Tiếng Trung & Tiếng Việt)
ORIGINAL_SOUND_MARKERS = (
    "原声",
    "配音",
    "original sound",
    "original audio",
    "âm thanh gốc",
    "nhạc nền -",
)


def resolve_channel_profile(channel_arg: str) -> Dict[str, Any]:
    """Phân giải tham số `--channel` (1, 2, 3, 4 hoặc tên profile) sang cấu hình kênh."""
    key = str(channel_arg).strip().lower()
    profile_name = CHANNEL_ALIASES.get(key)
    if not profile_name or profile_name not in CHANNEL_PROFILES:
        valid = ", ".join(sorted(CHANNEL_PROFILES.keys()))
        raise ValueError(
            f"Kênh '{channel_arg}' không hợp lệ. Chọn 1, 2, 3, 4 hoặc một trong: {valid}"
        )
    return CHANNEL_PROFILES[profile_name]


class StoryAudioCrawler:
    """
    Cào tự động các Audio / Video kể chuyện đang viral (Storytelling / Spoken Voice)
    trên TikTok và Douyin, hỗ trợ phân luồng 4 kênh TikTok chuyên biệt (`channel_1` -> `channel_4`):
    1. Thời lượng: 30s - 120s & Chống trùng lặp qua `story_audio_history.json`
    2. Filter Engine: Tối thiểu 20,000 lượt thích (Likes), loại bỏ Livestream (`直播`), Quảng cáo bán hàng (`带货`),
       và loại bỏ video chỉ ghép ảnh tĩnh không có chuyển động video.
    3. Voice Density Filter (Whisper): Kiểm tra thực tế số câu thoại >= 3 câu VÀ
       tổng thời lượng giọng nói chiếm >= 50% độ dài video.
    4. Quản lý hàng đợi Ready / Posted (`output/channel_X/ready/` & `output/channel_X/posted/`)
       đồng bộ với Master CSV (`output/danh_sach_video.csv`).
    """

    def __init__(
        self,
        project_root: Path,
        min_duration: float = 15.0,
        max_duration: float = 2400.0,
        min_segments: int = 2,
        min_speech_ratio: float = 0.25,
        min_likes: int = 10,
        min_shares_saves: int = 0,
        whisper_model: Optional[str] = None,
    ):
        self.project_root = Path(project_root)
        self.history_path = self.project_root / "story_audio_history.json"
        self.output_root = self.project_root / "output"
        self.csv_path = self.output_root / "danh_sach_video.csv"
        self.temp_root = self.project_root / "workspace_temp" / "crawler_candidates"
        self.temp_root.mkdir(parents=True, exist_ok=True)

        # Khởi tạo sẵn cấu trúc thư mục ready/ và posted/ cho 4 kênh và đồng bộ dữ liệu cũ
        self.ensure_channel_directories()

        self.min_duration = min_duration
        self.max_duration = max_duration
        self.min_segments = min_segments
        self.min_speech_ratio = min_speech_ratio
        self.min_likes = min_likes
        self.min_shares_saves = min_shares_saves
        self._transcriber: Optional[AudioTranscriber] = None
        self._whisper_model = whisper_model
        self.rejected_cache_path = self.project_root / "workspace_temp" / "rejected_candidates_cache.json"
        self._rejected_cache: Dict[str, Dict[str, Any]] = self._load_rejected_cache()
        self.history = self._load_history()

    @property
    def transcriber(self) -> AudioTranscriber:
        if self._transcriber is None:
            self._transcriber = AudioTranscriber(model_size=self._whisper_model)
        return self._transcriber

    def ensure_channel_directories(self) -> None:
        """
        Đảm bảo 4 thư mục kênh `output/channel_1` .. `output/channel_4` cùng 2 thư mục con
        `ready/` và `posted/` luôn tồn tại, đồng thời tự động dọn dẹp & di chuyển các file `.mp4`
        nằm trực tiếp trong `output/channel_X/` vào `output/channel_X/ready/`.
        """
        self.output_root.mkdir(parents=True, exist_ok=True)
        for profile in CHANNEL_PROFILES.values():
            ch_dir = self.output_root / profile["folder_name"]
            ready_dir = ch_dir / "ready"
            posted_dir = ch_dir / "posted"
            ready_dir.mkdir(parents=True, exist_ok=True)
            posted_dir.mkdir(parents=True, exist_ok=True)

            # Tự động chuyển các file .mp4 nằm trực tiếp ở output/channel_X/ vào output/channel_X/ready/
            for mp4_file in ch_dir.glob("*.mp4"):
                if mp4_file.is_file():
                    dest = ready_dir / mp4_file.name
                    if dest.exists():
                        dest.unlink()
                    shutil.move(str(mp4_file), str(dest))
                    logger.info(f"Đã chuyển video vào hàng đợi chờ đăng: {dest}")

        # Dọn dẹp các file video test/rác cũ nằm trực tiếp ngoài thư mục output/
        for stray_mp4 in self.output_root.glob("*.mp4"):
            if stray_mp4.is_file():
                stray_mp4.unlink(missing_ok=True)
                logger.info(f"Đã dọn dẹp file video test cũ ngoài thư mục gốc output/: {stray_mp4.name}")

        # Đảm bảo file CSV được nâng cấp lên schema chuẩn (có cột status=READY/POSTED và posted_at)
        self._upgrade_master_csv_schema()

    def _collect_all_known_posted_story_ids_and_files(self) -> Tuple[Set[str], Set[str]]:
        """
        Thu thập toàn bộ `story_id` và `filename` đã từng được đăng trên cả 4 kênh từ:
        1. Thư mục `output/<channel>/posted/*.mp4`
        2. File `output/danh_sach_video.csv` (cột `status == POSTED`)
        3. File `uploaded_videos_registry.json` (sổ cái chống đăng trùng vĩnh viễn)
        4. File `remote_telemetry/intel_status_report.json` (lịch sử telemetry upload)
        5. Tập hạt giống `KNOWN_POSTED_IDS` đã xác nhận từ lịch sử Git.
        """
        posted_ids: Set[str] = {
            "7690915418453708052",
            "7691716032381127966",
            "7694494576270216478",
            "7653148698738335945",
            "7640576010862205938",
            "7696217946204441869",
            "7699677240048569621",
            "7698936354142506260",
            "7698023893977599272",
            "7697561971461197082",
            "7682055125342424341",
            "7670439173538549012",
            "7699354713556323590",
            "7699307811645410580",  # Bản trùng Bông cúc số 143
            "7698192203855809812",  # Bông cúc số 141 (đã đăng lúc 08:30 SA đạt 3,005 views)
            "7698309790610640148",  # Bản trùng Bông cúc số 141
            "7701981706227698964",  # Bản trùng Bông cúc số 141
            "7698906930793680148",  # Bông cúc số 142 (đã đăng)
            "7698739758792543508",  # Bản trùng Bông cúc số 142
            "7701190176676121877",  # Bông cúc số 146 (đã đăng)
            "7701531433168358677",  # Bản trùng Bông cúc số 146
            "7214839079408520452",  # Video Douyin lệch motip đã xóa
            "7650380932804906261",
            "7683492499272273173",
            "7698299779394080050",
            "7638714267462561417",
            "1R2G1hRYKKQ", "6714103873667173646", "6740543560279477507", "6868106031671627016",
            "7229243919555480887", "7254524593694608651", "72w2MZKluvg", "7372254906020859148",
            "7399272270973177124", "7464198303807245608", "7552470440078249227", "7597740771093138718",
            "7599812377127850560", "7617108715614866720", "7628956379604159765", "7629803455813243043",
            "7632736494406438162", "7633061533374827797", "7633372395427941652", "7636735907755773202",
            "7638184065786631546", "7649090399869777051", "7656305238692973832", "7656458366373350663",
            "7656683365013179655", "7659099729062903625", "7661486125428559112", "7663279320877616392",
            "7664467357850488071", "7665657536728567047", "7668157404000931079", "7668708297821670663",
            "7670306567077629205", "7672330697012497671", "7678489140266126612", "7680421803159833877",
            "7681137499921550619", "7681180131586559252", "7682408323186150677", "7683183620114156821",
            "7683258021358669077", "7683861627950648596", "7683967426475609351", "7684163510250507541",
            "7684611088683519253", "7684980163959950612", "7685359044369894677", "7686077455564988992",
            "7686087505615195412", "7687947200969657620", "7688314097850404116", "7688705812809960725",
            "7689059278321241350", "7689800524379458817", "7690752235659185414", "7692989950672768263",
            "7693332511530781972", "7693908916241042695", "7695359399006620934", "7695990805097401618",
            "7696730565881515282", "7697267839144594709", "7697440750308429098", "7697471240776240400",
            "7697500395819650310", "7697638039421455637", "7697650250793651486", "7697778349690670357",
            "7698223650570276134", "7698371375077018888", "7698594900329221397", "7698980197327965448",
            "7699288031840308500", "7700057407061331220", "7700060081739582721", "7700149454669843732",
            "7700254944028364052", "7700764387950300436", "7700789370625805598",
            "7684235157036879124", "7473815778035289378", "7703396595689213204",
            "7581027567194298984", "6862280720614739204",
            "ChBS_r_mC5Y", "FAP6RhvxATM", "IgOE5mwunVI", "QjNcEG68q_c", "YjmXoARv1Ko", "ZWJfOStWq8M",
            "hmDRy0NjfzM", "v5Hs6tww2b0", "wHMzoqtE3Sk",
        }
        posted_filenames: Set[str] = {
            "20261023_090135_tiktok_story_7690915418453708052.mp4",
            "20261025_140905_tiktok_story_7691716032381127966.mp4",
            "20261025_145613_tiktok_story_7691716032381127966.mp4",
            "20261025_142722_tiktok_story_7694494576270216478.mp4",
            "20261025_163628_douyin_story_7653148698738335945.mp4",
            "20261025_165507_douyin_story_7640576010862205938.mp4",
            "20261025_172156_tiktok_story_7696217946204441869.mp4",
            "20261025_170051_tiktok_story_7699677240048569621.mp4",
            "20261025_181833_tiktok_story_7698936354142506260.mp4",
        }

        def _extract_sid(text: str) -> str:
            m = re.search(
                r"(?:tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                str(text or ""),
                re.IGNORECASE,
            )
            if m:
                return re.split(r"_(?:bongcuc|gautrucden)_", m.group(1))[0]
            m2 = re.search(r"/(?:video|reel|shorts)/([A-Za-z0-9_-]+)", str(text or ""))
            return m2.group(1) if m2 else ""

        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            posted_dir = self.output_root / ch_folder / "posted"
            if posted_dir.exists():
                for mp4 in posted_dir.glob("*.mp4"):
                    if mp4.is_file():
                        if ch_folder == "audio_dem_khuyen" and not any(
                            tag in mp4.name.lower() for tag in ("bongcuc_v7_s", "bongcuc_v8_s")
                        ):
                            continue
                        posted_filenames.add(mp4.name)
                        sid = _extract_sid(mp4.name)
                        if sid:
                            posted_ids.add(sid)

        if self.csv_path.exists():
            try:
                with open(self.csv_path, mode="r", newline="", encoding="utf-8", errors="replace") as rf:
                    for row in csv.DictReader(rf):
                        st = (row.get("status") or "").strip().upper()
                        fn = (row.get("filename") or "").strip()
                        s_url = (row.get("source_url") or "").strip()
                        if st == "POSTED" or "/posted/" in fn:
                            sid = _extract_sid(fn) or _extract_sid(s_url)
                            if sid and str(sid).startswith("9900") and not any(
                                tag in fn.lower() for tag in ("bongcuc_v7_s", "bongcuc_v8_s")
                            ):
                                continue
                            if fn:
                                posted_filenames.add(Path(fn).name)
                            if sid:
                                posted_ids.add(sid)
            except Exception:
                pass

        reg_path = self.project_root / "uploaded_videos_registry.json"
        if reg_path.exists():
            try:
                reg_data = json.loads(reg_path.read_text(encoding="utf-8"))
                v7_posted_sids = set()
                for fn in reg_data.get("posted_filenames") or []:
                    if fn:
                        fn_name = Path(str(fn)).name
                        posted_filenames.add(fn_name)
                        if any(tag in fn_name.lower() for tag in ("bongcuc_v7_s", "bongcuc_v8_s")):
                            s_v7 = _extract_sid(fn_name)
                            if s_v7:
                                v7_posted_sids.add(s_v7)
                for sid in reg_data.get("posted_story_ids") or []:
                    if sid:
                        s_str = str(sid)
                        if s_str.startswith("9900") and s_str not in v7_posted_sids:
                            continue
                        posted_ids.add(s_str)
            except Exception:
                pass

        telem_path = self.project_root / "remote_telemetry" / "intel_status_report.json"
        if telem_path.exists():
            try:
                tdata = json.loads(telem_path.read_text(encoding="utf-8"))
                events = list(tdata.get("recent_events") or [])
                if tdata.get("latest_event"):
                    events.append(tdata["latest_event"])
                for ev in events:
                    if isinstance(ev, dict) and ev.get("event_type") == "upload":
                        vfile = str((ev.get("details") or {}).get("video_file") or "").strip()
                        if vfile:
                            sid = _extract_sid(vfile)
                            if sid and str(sid).startswith("9900") and not any(
                                tag in vfile.lower() for tag in ("bongcuc_v7_s", "bongcuc_v8_s")
                            ):
                                continue
                            posted_filenames.add(Path(vfile).name)
                            if sid:
                                posted_ids.add(sid)
            except Exception:
                pass

        for ledger_path in (
            self.project_root / "multi_platform_post_ledger.json",
            self.project_root / "data" / "multi_platform_post_ledger.json",
        ):
            if ledger_path.exists():
                try:
                    ldata = json.loads(ledger_path.read_text(encoding="utf-8"))
                    if isinstance(ldata, dict):
                        for k, v in ldata.items():
                            k_name = Path(str(k)).name
                            sid = _extract_sid(k_name) or _extract_sid(str(v))
                            if sid and str(sid).startswith("9900") and not any(
                                tag in k_name.lower() for tag in ("bongcuc_v7_s", "bongcuc_v8_s")
                            ):
                                continue
                            if k_name.endswith(".mp4"):
                                posted_filenames.add(k_name)
                            if sid:
                                posted_ids.add(sid)
                except Exception:
                    pass

        # Mở khóa các story_id của kênh audio_dem_khuyen đã bị mất trên kênh và chưa được khôi phục sang bongcuc_v6_s
        try:
            from .bongcuc_splitter import BongCucYouTubeSplitter

            lost_repost_sids = BongCucYouTubeSplitter.get_lost_story_ids_needing_repost(self.project_root)
            posted_ids -= lost_repost_sids
        except Exception:
            pass

        return posted_ids, posted_filenames

    def _load_history(self) -> Dict[str, Any]:
        """Đọc lịch sử các video_id và sound_id đã xử lý từ `story_audio_history.json` + đồng bộ ổ cứng."""
        data: Dict[str, Any] = {"video_ids": [], "sound_ids": [], "items": []}
        if self.history_path.exists():
            try:
                loaded = json.loads(self.history_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    loaded.setdefault("video_ids", [])
                    loaded.setdefault("sound_ids", [])
                    loaded.setdefault("items", [])
                    data = loaded
            except Exception as exc:
                logger.warning(f"Không thể đọc {self.history_path}: {exc}")

        try:
            from .bongcuc_splitter import BongCucYouTubeSplitter

            lost_repost_sids = BongCucYouTubeSplitter.get_lost_story_ids_needing_repost(self.project_root)
            if lost_repost_sids:
                data["video_ids"] = [str(v) for v in data.get("video_ids", []) if str(v) not in lost_repost_sids]

            posted_ids, _ = self._collect_all_known_posted_story_ids_and_files()
            # Chỉ giữ các ID 9900* thực sự thuộc chuẩn bongcuc_v7/v8 trên kênh audio_dem_khuyen mới
            valid_v7_sids: Set[str] = {s for s in posted_ids if str(s).startswith("9900")}
            adk_dir = self.output_root / "audio_dem_khuyen"
            for sub in ("ready", "posted"):
                sd = adk_dir / sub
                if sd.exists():
                    patterns = ("*bongcuc_v8_s*.mp4",) if sub == "ready" else ("*bongcuc_v7_s*.mp4", "*bongcuc_v8_s*.mp4")
                    for pat in patterns:
                        for mp4 in sd.glob(pat):
                            m_v7 = re.search(r"_story_([A-Za-z0-9_-]+)", mp4.stem, re.IGNORECASE)
                            if m_v7:
                                valid_v7_sids.add(m_v7.group(1).split("_bongcuc_")[0])
            data["video_ids"] = [
                str(v)
                for v in data.get("video_ids", [])
                if not str(v).startswith("9900") or str(v) in valid_v7_sids
            ]
            existing_vids = set(str(v) for v in data.get("video_ids", []))
            for sid in posted_ids:
                if sid not in existing_vids:
                    data["video_ids"].append(sid)
                    existing_vids.add(sid)
            for profile in CHANNEL_PROFILES.values():
                ch_folder = profile["folder_name"]
                for sub in ("ready", "posted"):
                    sub_dir = self.output_root / ch_folder / sub
                    if sub_dir.exists():
                        for mp4 in sub_dir.glob("*.mp4"):
                            if ch_folder == "audio_dem_khuyen":
                                allowed_tags = ("bongcuc_v8_s",) if sub == "ready" else ("bongcuc_v7_s", "bongcuc_v8_s")
                                if not any(t in mp4.name.lower() for t in allowed_tags):
                                    continue
                            if ch_folder == "video_AI_hay" and "gautrucden_v1_s" not in mp4.name.lower():
                                continue
                            m = re.search(
                                r"(?:tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                                mp4.stem,
                                re.IGNORECASE,
                            )
                            if m:
                                sid_val = re.split(r"_(?:bongcuc|gautrucden)_", m.group(1))[0]
                                if sid_val and sid_val not in existing_vids:
                                    data["video_ids"].append(sid_val)
                                    existing_vids.add(sid_val)
        except Exception:
            pass
        return data

    def save_to_history(
        self,
        video_id: str,
        sound_id: str,
        platform: str,
        genre: str,
        source_url: str,
        output_filename: str,
        channel: str = "",
    ) -> None:
        """Lưu `video_id` và `sound_id` vào `story_audio_history.json` để tránh cào trùng."""
        self.history = self._load_history()
        if video_id and str(video_id) not in self.history["video_ids"]:
            self.history["video_ids"].append(str(video_id))
        if sound_id and str(sound_id) not in self.history["sound_ids"]:
            self.history["sound_ids"].append(str(sound_id))

        self.history["items"].append(
            {
                "channel": channel,
                "video_id": str(video_id),
                "sound_id": str(sound_id),
                "platform": platform,
                "genre": genre,
                "source_url": source_url,
                "output_filename": output_filename,
                "crawled_at": datetime.now().isoformat(timespec="seconds"),
            }
        )
        self.history_path.write_text(
            json.dumps(self.history, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _load_rejected_cache(self) -> Dict[str, Dict[str, Any]]:
        """Đọc bộ đệm các video_id đã bị bộ lọc loại bỏ (có hạn dùng TTL) để chống vòng lặp Zombie."""
        if not self.rejected_cache_path.exists():
            return {}
        try:
            raw = json.loads(self.rejected_cache_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return {}
            now_ts = time.time()
            cleaned: Dict[str, Dict[str, Any]] = {}
            for k, v in raw.items():
                if isinstance(v, dict) and float(v.get("expires_at") or 0.0) > now_ts:
                    cleaned[str(k)] = v
            return cleaned
        except Exception:
            return {}

    def _mark_candidate_rejected(
        self, video_id: str, reason: str, ttl_hours: float = 720.0
    ) -> None:
        """Lưu video_id bị loại vào `workspace_temp/rejected_candidates_cache.json` để không tải & chạy Whisper lặp lại."""
        vid_str = str(video_id or "").strip()
        if not vid_str:
            return
        now_ts = time.time()
        cache = self._load_rejected_cache()
        cache[vid_str] = {
            "reason": str(reason or "rejected")[:120],
            "rejected_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "expires_at": round(now_ts + max(1.0, float(ttl_hours)) * 3600.0, 1),
        }
        # Giới hạn kích thước tối đa 3000 mục gần nhất
        if len(cache) > 3000:
            items_sorted = sorted(
                cache.items(), key=lambda kv: float(kv[1].get("expires_at") or 0.0), reverse=True
            )
            cache = dict(items_sorted[:3000])
        self._rejected_cache = cache
        try:
            self.rejected_cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.rejected_cache_path.write_text(
                json.dumps(cache, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def is_candidate_rejected(self, video_id: str) -> bool:
        """Kiểm tra nhanh xem video_id có đang nằm trong bộ đệm loại trừ (chưa hết hạn TTL) không."""
        vid_str = str(video_id or "").strip()
        if not vid_str:
            return False
        entry = self._rejected_cache.get(vid_str)
        if not entry and self.rejected_cache_path.exists():
            self._rejected_cache = self._load_rejected_cache()
            entry = self._rejected_cache.get(vid_str)
        if isinstance(entry, dict) and float(entry.get("expires_at") or 0.0) > time.time():
            return True
        return False

    def is_processed(self, video_id: str, sound_id: Optional[str] = None) -> bool:
        """Kiểm tra xem video_id hoặc sound_id đã từng được xử lý, bị loại vào cache, hoặc đã nằm trong ready/posted chưa."""
        vid_str = str(video_id).strip()
        if vid_str and self.is_candidate_rejected(vid_str):
            return True
        if vid_str in self.history.get("video_ids", []):
            return True
        if sound_id and str(sound_id) in self.history.get("sound_ids", []):
            return True
        if vid_str:
            posted_ids, _ = self._collect_all_known_posted_story_ids_and_files()
            if vid_str in posted_ids:
                return True
            for profile in CHANNEL_PROFILES.values():
                ch_folder = profile["folder_name"]
                for sub in ("ready", "posted"):
                    sub_dir = self.output_root / ch_folder / sub
                    if sub_dir.exists() and any(vid_str in f.name for f in sub_dir.glob("*.mp4")):
                        return True
        return False

    @staticmethod
    def is_strictly_chinese_or_vietnamese_video(
        title: str,
        music_title: str = "",
        region: str = "",
        author_id: str = "",
        platform: str = "tiktok",
    ) -> bool:
        """
        Bộ lọc ngôn ngữ & quốc gia nghiêm ngặt (Strict China & Vietnam Only Gate):
        - Chỉ cho phép video của Trung Quốc (chữ Hán / Douyin) và Việt Nam (dấu tiếng Việt / kênh Việt Nam).
        - Chặn tuyệt đối mọi video nước ngoài khác (Anh, Tây Ban Nha, Nga, Hàn, Nhật, Thái, Ấn Độ, Ả Rập, Indonesia...).
        """
        combined = f"{title or ''} {music_title or ''}".strip()
        auth_clean = (author_id or "").strip().lower().lstrip("@")

        if auth_clean == "guangzhoujianglan_mx" or auth_clean.endswith("_mx"):
            return False

        # Chặn tuyệt đối các hệ chữ viết ngoài Trung Quốc & Việt Nam:
        # Kana Nhật (\u3040-\u30ff), Hangul Hàn (\uac00-\ud7af), Cyrillic Nga (\u0400-\u04ff),
        # Ả Rập (\u0600-\u06ff), Thái (\u0e00-\u0e7f), Hindi Devanagari (\u0900-\u097f)
        if re.search(
            r"[\u3040-\u30ff\uac00-\ud7af\u1100-\u11ff\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\u0900-\u097f]",
            combined,
        ):
            return False

        if platform == "douyin":
            return True

        if auth_clean in KNOWN_VIETNAMESE_HANDLES:
            return True

        has_vi = has_vietnamese_diacritics(combined)
        has_zh = len(re.findall(r"[\u4e00-\u9fff]", combined)) >= 2

        if has_vi or has_zh:
            return True

        return False

    @staticmethod
    def is_valid_baby_ai_topic(title: str, music_title: str = "") -> bool:
        """
        Bộ lọc chủ đề chuyên biệt 100% cho kênh `baby_AI` (`channel_2_life_comedy`):
        - Bắt buộc nội dung phải thuộc chủ đề Em bé AI / Tiểu Béo Đại Béo (`小胖`, `大胖`, `AI萌娃`) / Mầm non (`萌娃搞笑日常`) / Đại Đầu Bô Lô (`大头菠萝`, `巨婴宝宝`).
        - Loại bỏ tuyệt đối các video người lớn, điện thoại iPhone/Live Photo, review phim, tình yêu đôi lứa, anh chị em người lớn (`小姐姐`, `小哥哥`, `宝子`).
        """
        combined = f"{title or ''} {music_title or ''}".lower()
        if re.search(r"^\s*\d{15,20}", combined):
            return False
        adult_offtopic_markers = (
            "iphone",
            "live图",
            "live photo",
            "实况",
            "手机",
            "拍照",
            "修图",
            "自拍",
            "穿搭",
            "ootd",
            "美妆",
            "护肤",
            "减肥",
            "健身",
            "电影",
            "解说",
            "电视剧",
            "总裁",
            "豪门",
            "淋浴",
            "爱夫",
            "夫妻幽默",
            "情侣",
            "男女朋友",
            "男朋友",
            "女朋友",
            "相亲",
            "前任",
            "分手",
            "夜店",
            "蹦迪",
            "小姐姐",
            "小哥哥",
            "女孩子",
            "男孩子",
            "宝子",
            "淘宝",
            "充电宝",
            "支付宝",
            "吃糖果",
            "糖果视频",
            "棒棒糖",
            "phngnhphng",
        )
        for bad in adult_offtopic_markers:
            if bad in combined:
                return False

        baby_markers = (
            "萌娃",
            "ai萌娃",
            "人类幼崽",
            "幼崽",
            "大头菠萝",
            "巨婴",
            "小胖",
            "大胖",
            "小宝",
            "大宝",
            "熊孩子",
            "宝宝",
            "小宝宝",
            "婴儿",
            "奶娃",
            "小奶",
            "童言",
            "小朋友",
            "幼儿园",
            "骗你生女儿",
            "骗你生儿子",
            "em bé",
            "embe",
            "mẹ và bé",
            "mevabe",
            "baby",
        )
        return any(m in combined for m in baby_markers)

    @staticmethod
    def is_blacklisted_content(text: str, platform: str = "douyin") -> bool:
        """
        Kiểm tra xem tiêu đề / mô tả video có chứa từ khóa bán hàng, review sản phẩm,
        livestream, quảng cáo hoặc mẹo vặt linh tinh không.
        """
        lowered = (text or "").lower()
        for kw in CONTENT_BLACKLIST_DOUYIN:
            if kw.lower() in lowered:
                return True
        for kw in CONTENT_BLACKLIST_TIKTOK:
            if kw.lower() in lowered:
                return True
        return False

    @staticmethod
    def is_original_story_sound(
        music_title: str,
        is_original_flag: Optional[bool] = None,
        video_desc: str = "",
    ) -> Tuple[bool, bool]:
        """
        Kiểm tra âm thanh gốc (Original Voice Filter) & Blacklist nội dung rác:
        Trả về `(allowed, is_explicit_original)`:
        - `allowed = False` nếu phát hiện bài hát thương mại / EDM / Remix / Bán hàng / Livestream / Quảng cáo.
        - `is_explicit_original = True` nếu có nhãn `原声` hoặc `original sound`.
        """
        combined = f"{music_title} {video_desc}".lower()
        for bad_kw in MUSIC_BLACKLIST_KEYWORDS:
            if bad_kw in combined:
                return False, False

        if StoryAudioCrawler.is_blacklisted_content(combined):
            return False, False

        title_lower = (music_title or "").lower()
        is_explicit_orig = bool(is_original_flag) or any(
            marker in title_lower for marker in ORIGINAL_SOUND_MARKERS
        )

        if "原声中的歌曲" in music_title and not any(
            story_kw in video_desc
            for story_kw in (
                "故事",
                "文案",
                "语录",
                "配音",
                "有声",
                "小说",
                "感情",
                "经历",
                "解说",
                "动画",
                "修仙",
                "玄幻",
                "搞笑",
                "日常",
                "喜剧",
                "短剧",
                "萌娃",
                "幼崽",
                "宝宝",
            )
        ):
            return False, False

        return True, is_explicit_orig

    def _build_seed_url_candidates(
        self, seed_urls: List[str], genre_label: str
    ) -> Tuple[List[Dict[str, Any]], List[str], List[str]]:
        """
        Giải nén và tạo danh sách ứng viên ưu tiên số 1 trực tiếp từ các link video mẫu (`seed_video_urls`),
        đồng thời bóc tách thêm `hashtag_id` và `music_id` từ các video mẫu Douyin để tìm video liên quan.
        """
        candidates: List[Dict[str, Any]] = []
        extra_ch_ids: List[str] = []
        extra_music_ids: List[str] = []

        if not seed_urls:
            return candidates, extra_ch_ids, extra_music_ids

        downloader = VideoDownloader(work_dir=self.temp_root)
        dy_session = requests.Session()
        guest_cookies = fetch_douyin_guest_cookies()
        for domain in (".iesdouyin.com", ".douyin.com"):
            for ck_name, ck_val in guest_cookies.items():
                dy_session.cookies.set(ck_name, ck_val, domain=domain)

        for raw_url in seed_urls:
            try:
                clean_url = downloader.extract_url_from_text(raw_url)
                if "guangzhoujianglan_mx" in clean_url.lower():
                    continue
                platform = downloader.detect_platform(clean_url)
                resolved_url, vid = downloader.resolve_short_url(clean_url, platform)
                if not vid:
                    continue

                if platform == "douyin":
                    if self.is_processed(vid):
                        continue
                    detail = self._fetch_douyin_item_detail(dy_session, vid) or {}
                    for te in detail.get("text_extra") or []:
                        hid = str(te.get("hashtag_id") or "")
                        hname = str(te.get("hashtag_name") or "")
                        if hid and hid not in extra_ch_ids and "淋浴" not in hname:
                            extra_ch_ids.append(hid)
                    music_obj = detail.get("music") or {}
                    mid = str(music_obj.get("mid") or "")
                    if mid and mid not in extra_music_ids:
                        extra_music_ids.append(mid)

                    duration = float((detail.get("video") or {}).get("duration") or 60000.0) / 1000.0
                    desc = str(detail.get("desc") or f"douyin_{vid}")
                    stats = detail.get("statistics") or {}
                    digg = int(stats.get("digg_count") or 100000)
                    share = int(stats.get("share_count") or 1000)
                    collect = int(stats.get("collect_count") or 1000)

                    candidates.append(
                        {
                            "platform": "douyin",
                            "genre": genre_label,
                            "video_id": vid,
                            "sound_id": mid or f"dy_seed_{vid}",
                            "source_url": f"https://www.douyin.com/video/{vid}",
                            "duration": duration,
                            "title": desc,
                            "music_title": str(music_obj.get("title") or "原声"),
                            "is_original": True,
                            "is_recent_30d": True,
                            "is_seed": True,
                            "is_vietnamese": False,
                            "play_count": max(digg * 15, 200000),
                            "digg_count": digg,
                            "share_count": share,
                            "collect_count": collect,
                            "shares_and_saves": share + collect,
                            "engagement_score": 10_000_000 + digg,
                        }
                    )
                else:
                    if self.is_processed(vid):
                        continue
                    handle_match = re.search(r"tiktok\.com/@([^/?#]+)", resolved_url)
                    author_handle = (handle_match.group(1) if handle_match else "").lower()
                    if author_handle == "guangzhoujianglan_mx" or author_handle.endswith("_mx"):
                        continue
                    is_vi = author_handle in KNOWN_VIETNAMESE_HANDLES

                    candidates.append(
                        {
                            "platform": "tiktok",
                            "genre": genre_label,
                            "video_id": vid,
                            "sound_id": f"tt_seed_{vid}",
                            "source_url": resolved_url,
                            "duration": 120.0,
                            "title": "",
                            "music_title": "original sound",
                            "is_original": True,
                            "is_recent_30d": True,
                            "is_seed": True,
                            "is_vietnamese": is_vi,
                            "author_handle": author_handle,
                            "play_count": 300000,
                            "digg_count": 100000,
                            "share_count": 1000,
                            "collect_count": 1000,
                            "shares_and_saves": 2000,
                            "engagement_score": 10_000_000,
                        }
                    )
            except Exception as exc:
                logger.warning(f"Không thể phân giải link mẫu {raw_url}: {exc}")

        return candidates, extra_ch_ids, extra_music_ids

    def discover_tiktok_channel_videos(
        self,
        handle_or_url: str,
        genre_label: str = "storytime",
        max_videos: int = 30,
    ) -> List[Dict[str, Any]]:
        """
        Lấy toàn bộ danh sách video từ một kênh TikTok (`@handle` hoặc link kênh `https://www.tiktok.com/@handle`)
        bằng API `/api/creator/item_list/` với chữ ký TLS `safari15_5`.
        Chỉ lấy kênh Trung Quốc hoặc Việt Nam và ưu tiên sắp xếp theo lượt xem (playCount) cao nhất.
        """
        raw = handle_or_url.strip()
        handle_match = re.search(r"tiktok\.com/@([^/?#\s]+)", raw)
        if handle_match:
            handle = handle_match.group(1).strip().lstrip("@")
        else:
            handle = raw.lstrip("@").strip().split("/")[0]

        handle_lower = handle.lower()
        if handle_lower == "guangzhoujianglan_mx" or handle_lower.endswith("_mx"):
            logger.info(f"Bỏ qua kênh nước ngoài ngoài Trung/Việt: @{handle}")
            return []

        sec_uid = KNOWN_TIKTOK_SEC_UIDS.get(handle_lower)
        if not sec_uid:
            try:
                prof_resp = creq.get(
                    f"https://www.tiktok.com/@{handle}",
                    impersonate="safari15_5",
                    timeout=15,
                )
                sec_match = re.search(r'"secUid":"([^"]+)"', prof_resp.text)
                if sec_match:
                    sec_uid = sec_match.group(1)
            except Exception as exc:
                logger.warning(f"Không thể lấy secUid cho kênh @{handle}: {exc}")

        if not sec_uid:
            logger.warning(f"Không tìm thấy secUid cho kênh TikTok @{handle}.")
            return []

        candidates: List[Dict[str, Any]] = []
        seen_ids = set()
        cursor = str(int(time.time() * 1000))
        has_cookies = bool(os.getenv("COOKIES_FILE") and Path(os.getenv("COOKIES_FILE", "")).is_file())

        for _page in range(max(1, (max_videos + 14) // 15)):
            if len(candidates) >= max_videos:
                break
            try:
                resp = creq.get(
                    "https://www.tiktok.com/api/creator/item_list/",
                    params={
                        "aid": "1988",
                        "count": "15",
                        "cursor": cursor,
                        "secUid": sec_uid,
                        "type": "1",
                        "language": "vi",
                    },
                    headers={"Referer": f"https://www.tiktok.com/@{handle}"},
                    impersonate="safari15_5",
                    timeout=15,
                )
                if resp.status_code != 200 or not resp.text:
                    break
                data = resp.json()
                item_list = data.get("itemList") or []
                if not item_list:
                    break

                for item in item_list:
                    vid = str(item.get("id") or "")
                    if not vid or vid in seen_ids:
                        continue
                    seen_ids.add(vid)

                    if self.is_processed(vid):
                        continue

                    # Bỏ qua bài ảnh tĩnh hoặc bài ShortDrama khóa playAddr khi chưa có COOKIES_FILE
                    if item.get("imagePost"):
                        continue
                    video_obj = item.get("video") or {}
                    play_addr = video_obj.get("playAddr") or video_obj.get("downloadAddr") or ""
                    if not play_addr and item.get("dramaInfo") and not has_cookies:
                        continue

                    duration = float(video_obj.get("duration") or 60.0)
                    if not (self.min_duration <= duration <= max(self.max_duration, 900.0)):
                        continue

                    desc = str(item.get("desc") or "")
                    # Khử trùng lặp theo số tập (ví dụ "Bông cúc số 141", "Zin Audio Số 120") khi kênh nguồn đăng 1 tập nhiều lần
                    ep_match = re.search(r"(?:bông cúc|zin audio|tập|số)\s*(\d+)", desc.lower())
                    ep_key = f"{handle_lower}_ep_{ep_match.group(1)}" if ep_match else ""
                    if ep_key:
                        # Chặn các tập Bông Cúc đã từng đăng trên kênh audio_dem_khuyen (141, 142, 143, 146)
                        if handle_lower == "bongcucaudio04" and ep_match.group(1) in ("141", "142", "143", "146"):
                            continue
                        if any(c.get("episode_key") == ep_key for c in candidates):
                            continue
                    music_obj = item.get("music") or {}
                    music_title = str(music_obj.get("title") or "original sound")

                    if not self.is_strictly_chinese_or_vietnamese_video(
                        title=desc,
                        music_title=music_title,
                        author_id=handle_lower,
                        platform="tiktok",
                    ):
                        continue

                    stats = item.get("stats") or {}
                    play_cnt = int(stats.get("playCount") or 0)
                    digg = int(stats.get("diggCount") or 0)
                    share = int(stats.get("shareCount") or 0)
                    collect = int(stats.get("collectCount") or 0)
                    sound_id = str(music_obj.get("id") or f"tt_ch_{vid}")
                    is_vi = (
                        handle_lower in KNOWN_VIETNAMESE_HANDLES
                        or has_vietnamese_diacritics(desc)
                    )

                    candidates.append(
                        {
                            "platform": "tiktok",
                            "genre": genre_label,
                            "video_id": vid,
                            "sound_id": sound_id,
                            "episode_key": ep_key,
                            "source_url": f"https://www.tiktok.com/@{handle}/video/{vid}",
                            "duration": duration,
                            "title": desc,
                            "music_title": music_title,
                            "is_original": True,
                            "is_recent_30d": True,
                            "is_channel_video": True,
                            "is_vietnamese": is_vi,
                            "author_handle": handle_lower,
                            "play_count": play_cnt,
                            "digg_count": digg,
                            "share_count": share,
                            "collect_count": collect,
                            "shares_and_saves": share + collect,
                            "engagement_score": 1_000_000 + play_cnt + digg * 5 + (share + collect) * 10,
                        }
                    )

                last_ctime = item_list[-1].get("createTime")
                if not last_ctime or len(item_list) < 5:
                    break
                cursor = str(int(last_ctime) * 1000)
            except Exception as exc:
                logger.debug(f"Lỗi lấy danh sách video kênh @{handle}: {exc}")
                break

        # Sắp xếp ưu tiên các video có lượt xem (play_count) và tương tác cao nhất trong kênh mẫu
        candidates.sort(
            key=lambda x: (int(x.get("play_count") or 0), int(x.get("digg_count") or 0)),
            reverse=True,
        )
        logger.info(
            f"Đã quét kênh TikTok @{handle}: tìm thấy {len(candidates)} video Trung/Việt chưa xử lý (đã xếp theo view cao nhất)."
        )
        return candidates

    def _discover_douyin_by_music_ids(
        self, music_ids: List[str], genre_label: str, max_candidates: int = 15
    ) -> List[Dict[str, Any]]:
        """Tìm các video Douyin liên quan sử dụng cùng âm thanh gốc (`music_id`) với video mẫu."""
        if not music_ids:
            return []

        session = requests.Session()
        guest_cookies = fetch_douyin_guest_cookies()
        for domain in (".iesdouyin.com", ".douyin.com"):
            for ck_name, ck_val in guest_cookies.items():
                session.cookies.set(ck_name, ck_val, domain=domain)

        candidates: List[Dict[str, Any]] = []
        seen_vids = set()
        is_baby_channel = "channel_2" in genre_label or "baby" in genre_label.lower()

        for mid in music_ids:
            if len(candidates) >= max_candidates:
                break
            try:
                api_url = (
                    f"https://www.iesdouyin.com/web/api/v2/music/list/aweme/"
                    f"?music_id={mid}&count=20&cursor=0&aid=1128"
                )
                r = session.get(api_url, headers={"User-Agent": MOBILE_UA}, timeout=15)
                if r.status_code != 200:
                    continue
                aweme_list = r.json().get("aweme_list") or []
            except Exception as exc:
                logger.debug(f"Lỗi lấy music aweme Douyin {mid}: {exc}")
                continue

            for item in aweme_list:
                vid = str(item.get("aweme_id") or "")
                if not vid or vid in seen_vids or self.is_processed(vid):
                    continue
                seen_vids.add(vid)

                if (
                    item.get("images")
                    or item.get("aweme_type") in (2, 68, 150)
                    or item.get("is_ads")
                ):
                    continue

                video_obj = item.get("video") or {}
                duration = float(video_obj.get("duration") or 0.0) / 1000.0
                if not (self.min_duration <= duration <= self.max_duration):
                    continue

                desc = str(item.get("desc") or "")
                if not self.is_strictly_chinese_or_vietnamese_video(
                    title=desc, music_title="原声", platform="douyin"
                ):
                    continue
                if is_baby_channel and not self.is_valid_baby_ai_topic(desc):
                    continue

                stats = item.get("statistics") or {}
                digg = int(stats.get("digg_count") or 0)
                share = int(stats.get("share_count") or 0)
                collect = int(stats.get("collect_count") or 0)

                if digg < max(self.min_likes, 1000):
                    continue

                candidates.append(
                    {
                        "platform": "douyin",
                        "genre": genre_label,
                        "video_id": vid,
                        "sound_id": f"dy_music_{vid}",
                        "source_url": f"https://www.douyin.com/video/{vid}",
                        "duration": duration,
                        "title": desc,
                        "music_title": "原声",
                        "is_original": True,
                        "is_recent_30d": True,
                        "play_count": digg * 20,
                        "digg_count": digg,
                        "share_count": share,
                        "collect_count": collect,
                        "shares_and_saves": share + collect,
                        "engagement_score": digg + (share + collect) * 3,
                    }
                )

        candidates.sort(key=lambda x: int(x.get("engagement_score") or 0), reverse=True)
        return candidates

    def discover_for_channel(
        self,
        channel_arg: str,
        platform_override: Optional[str] = None,
        max_candidates: int = 50,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """
        Tự động thu thập ứng viên cho từng kênh (`channel_1` .. `channel_4`) theo đúng thứ tự ưu tiên:
        1. Trực tiếp các video trong danh sách link mẫu (`seed_video_urls`).
        2. Tất cả các video trong các kênh mẫu (`seed_channels`).
        3. Các video liên quan cùng chủ đề / hashtag / âm thanh (`douyin_challenge_ids`, `music_ids`, `tiktok_keywords`),
           chỉ lấy video của Trung Quốc & Việt Nam và có lượt view/tương tác cao.
        """
        profile = resolve_channel_profile(channel_arg)
        profile_key = profile["profile_key"]
        seed_urls: List[str] = profile.get("seed_video_urls") or []
        seed_channels: List[str] = profile.get("seed_channels") or []
        douyin_kws: List[str] = profile.get("douyin_keywords") or []
        tiktok_kws: List[str] = profile.get("tiktok_keywords") or []
        tiktok_cids: List[str] = list(profile.get("tiktok_challenge_ids") or [])
        douyin_cids: List[str] = list(profile.get("douyin_challenge_ids") or [])

        logger.info(
            f"Đã nạp cấu hình kênh [{profile_key}] -> Thư mục: output/{profile['folder_name']}/ready/ | "
            f"Link mẫu: {len(seed_urls)} | Kênh mẫu: {seed_channels} (Chế độ: Chỉ lấy Trung Quốc & Việt Nam View Cao)"
        )

        # 1. Lấy trực tiếp các video từ link mẫu của người dùng
        seed_candidates, extra_ch_ids, extra_music_ids = self._build_seed_url_candidates(
            seed_urls=seed_urls,
            genre_label=profile_key,
        )
        if platform_override:
            seed_candidates = [
                c for c in seed_candidates if c["platform"] == platform_override
            ]

        for cid in reversed(extra_ch_ids):
            if cid not in douyin_cids:
                douyin_cids.insert(0, cid)

        # 2. Lấy tất cả các video từ các kênh mẫu (interleave đều giữa các kênh mẫu, ưu tiên view cao)
        channel_candidates: List[Dict[str, Any]] = []
        if platform_override in (None, "tiktok") and seed_channels:
            per_channel_lists: List[List[Dict[str, Any]]] = []
            for ch_handle in seed_channels:
                ch_vids = self.discover_tiktok_channel_videos(
                    handle_or_url=ch_handle,
                    genre_label=profile_key,
                    max_videos=25,
                )
                if ch_vids:
                    per_channel_lists.append(ch_vids)
            max_ch_len = max((len(lst) for lst in per_channel_lists), default=0)
            for idx in range(max_ch_len):
                for lst in per_channel_lists:
                    if idx < len(lst):
                        channel_candidates.append(lst[idx])

        # 3. Lấy các video liên quan (cùng âm thanh gốc / cùng challenge / hashtag) có view cao
        douyin_candidates: List[Dict[str, Any]] = []
        tiktok_candidates: List[Dict[str, Any]] = []

        use_douyin = platform_override in (None, "douyin") and bool(douyin_kws or douyin_cids)
        use_tiktok = platform_override in (None, "tiktok") and bool(tiktok_kws or tiktok_cids)

        if use_douyin:
            if extra_music_ids:
                douyin_candidates.extend(
                    self._discover_douyin_by_music_ids(
                        music_ids=extra_music_ids,
                        genre_label=profile_key,
                        max_candidates=10,
                    )
                )
            douyin_candidates.extend(
                self._discover_douyin_by_challenge_ids(
                    ch_ids=douyin_cids,
                    genre_label=profile_key,
                    max_candidates=max_candidates,
                )
            )
            douyin_candidates.sort(
                key=lambda x: int(x.get("engagement_score") or 0),
                reverse=True,
            )

        if use_tiktok:
            clean_tt_kws = [kw.lstrip("#").strip() for kw in tiktok_kws if kw.strip()]
            tiktok_candidates = self._discover_tiktok_by_keywords(
                keywords=clean_tt_kws,
                max_candidates=max_candidates,
                preset_challenge_ids=tiktok_cids,
                channel_profile_key=profile_key,
            )
            tiktok_candidates.sort(
                key=lambda x: (
                    int(x.get("play_count") or 0),
                    int(x.get("engagement_score") or 0),
                ),
                reverse=True,
            )

        # 4. Mở rộng quét Đa Nền Tảng (YouTube Shorts + Facebook Reels + Instagram Reels)
        multi_candidates: List[Dict[str, Any]] = []
        multi_kws: List[str] = list(profile.get("multi_platform_keywords") or [])
        if (
            platform_override in (None, "youtube_shorts", "facebook_reels", "instagram_reels", "multi")
            and multi_kws
        ):
            if os.getenv("ENABLE_MULTI_PLATFORM_CRAWL", "1").strip() != "0":
                multi_candidates = self._discover_multi_platform_shorts(
                    keywords=multi_kws,
                    genre_label=profile_key,
                    max_candidates=max(12, max_candidates // 2),
                )

        # Gộp danh sách theo thứ tự ưu tiên: Link mẫu -> Kênh mẫu -> Video liên quan view cao (khử trùng lặp video_id)
        merged: List[Dict[str, Any]] = []
        seen_vids = set()

        for cand in seed_candidates + channel_candidates:
            vid = str(cand.get("video_id") or "")
            if vid and vid not in seen_vids:
                seen_vids.add(vid)
                merged.append(cand)

        related_pool: List[Dict[str, Any]] = []
        max_rel = max(len(douyin_candidates), len(tiktok_candidates), len(multi_candidates))
        for i in range(max_rel):
            if i < len(douyin_candidates):
                related_pool.append(douyin_candidates[i])
            if i < len(tiktok_candidates):
                related_pool.append(tiktok_candidates[i])
            if i < len(multi_candidates):
                related_pool.append(multi_candidates[i])

        for cand in related_pool:
            vid = str(cand.get("video_id") or "")
            if vid and vid not in seen_vids:
                seen_vids.add(vid)
                merged.append(cand)

        logger.info(
            f"Kênh [{profile_key}]: Tìm thấy tổng cộng {len(merged)} ứng viên Trung/Việt view cao "
            f"(Link mẫu: {len(seed_candidates)}, Kênh mẫu: {len(channel_candidates)}, "
            f"Douyin: {len(douyin_candidates)}, TikTok: {len(tiktok_candidates)}, Đa nền tảng Shorts/Reels: {len(multi_candidates)})."
        )
        return profile, merged[:max_candidates]

    @staticmethod
    def _parse_human_number(raw_str: str) -> int:
        s = str(raw_str or "").strip().upper().replace(",", "")
        if not s:
            return 0
        mult = 1
        if s.endswith("K"):
            mult = 1_000
            s = s[:-1]
        elif s.endswith("M") or s.endswith("TR"):
            mult = 1_000_000
            s = re.sub(r"(?:M|TR)$", "", s)
        elif s.endswith("B"):
            mult = 1_000_000_000
            s = s[:-1]
        try:
            return int(float(s) * mult)
        except Exception:
            return 0

    def _discover_facebook_and_instagram_reels(
        self,
        keywords: List[str],
        genre_label: str,
        seen_ids: Set[str],
        max_candidates: int = 8,
    ) -> List[Dict[str, Any]]:
        """
        Quét trực tiếp các video ngắn triệu view từ Facebook Reels (`facebook.com/reel/...`)
        và Instagram Reels (`instagram.com/reel/...`) theo bộ từ khóa chủ đề của từng kênh.
        """
        import urllib.parse
        import yt_dlp

        reels_candidates: List[Dict[str, Any]] = []
        reel_urls: List[Tuple[str, str]] = []
        seen_urls: Set[str] = set()

        class _SilentYtdlpLogger:
            def debug(self, msg: str) -> None:
                pass

            def warning(self, msg: str) -> None:
                pass

            def error(self, msg: str) -> None:
                pass

        # Ưu tiên các từ khóa tiếng Việt cho Facebook Reels/Watch, kết hợp từ khóa tiếng Trung
        sorted_kws = sorted(keywords, key=lambda k: 0 if has_vietnamese_diacritics(k) else 1)
        site_targets: List[Tuple[str, str, str]] = [
            (
                "facebook_reels",
                "site:facebook.com/reel/",
                r"https?://(?:www\.|m\.)?facebook\.com/reel/\d+",
            ),
        ]
        if os.getenv("COOKIES_FILE"):
            site_targets.append(
                (
                    "instagram_reels",
                    "site:instagram.com/reel/",
                    r"https?://(?:www\.)?instagram\.com/reel/[A-Za-z0-9_-]+",
                )
            )

        for kw in sorted_kws[:4]:
            clean_kw = kw.replace("#shorts", "").strip()
            if not clean_kw:
                continue
            for plat_tag, site_filter, regex_pat in site_targets:
                for search_url, param_key in (
                    ("https://search.yahoo.com/search", "p"),
                    ("https://html.duckduckgo.com/html/", "q"),
                ):
                    try:
                        resp = creq.get(
                            search_url,
                            params={param_key: f"{site_filter} {clean_kw}"},
                            impersonate="chrome",
                            timeout=8,
                        )
                        if resp.status_code == 200:
                            decoded = urllib.parse.unquote(resp.text)
                            found_in_engine = re.findall(regex_pat, decoded)
                            for m_url in found_in_engine:
                                canon = m_url.replace("://m.facebook.com/", "://www.facebook.com/").rstrip("/")
                                if canon not in seen_urls:
                                    seen_urls.add(canon)
                                    reel_urls.append((plat_tag, canon))
                            if found_in_engine:
                                break
                    except Exception as exc:
                        logger.debug(f"Reels search skipped for '{site_filter} {clean_kw}': {exc}")

        ydl_meta_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "socket_timeout": 8,
            "logger": _SilentYtdlpLogger(),
        }
        for plat_tag, r_url in reel_urls[:16]:
            if len(reels_candidates) >= max_candidates:
                break
            vid_match = re.search(r"/reel/([A-Za-z0-9_-]+)", r_url)
            vid = vid_match.group(1) if vid_match else ""
            if not vid or vid in seen_ids or self.is_processed(vid):
                continue
            try:
                with yt_dlp.YoutubeDL(ydl_meta_opts) as ydl:
                    info = ydl.extract_info(r_url, download=False)
                if not isinstance(info, dict):
                    continue
                dur = float(info.get("duration") or 0.0)
                if dur > 0 and not (self.min_duration <= dur <= min(self.max_duration, 180.0)):
                    continue
                raw_title = str(info.get("title") or info.get("description") or "").strip()
                if not raw_title:
                    continue

                # Trích xuất số view/reaction từ tiêu đề Facebook Reels nếu có ("58K views · 613 reactions | ...")
                parsed_views = 0
                parsed_likes = 0
                m_fb_stats = re.match(
                    r"^([\d.,KkMmBb]+)\s*(?:views|lượt xem)\s*·\s*([\d.,KkMmBb]+)\s*(?:reactions|lượt thích|cảm xúc)\s*\|\s*(.*)$",
                    raw_title,
                    flags=re.IGNORECASE | re.DOTALL,
                )
                if m_fb_stats:
                    parsed_views = self._parse_human_number(m_fb_stats.group(1))
                    parsed_likes = self._parse_human_number(m_fb_stats.group(2))
                    clean_title = m_fb_stats.group(3).strip()
                else:
                    clean_title = raw_title

                if not clean_title or not self.is_strictly_chinese_or_vietnamese_video(
                    title=clean_title, platform=plat_tag
                ):
                    continue

                view_cnt = max(int(info.get("view_count") or 0), parsed_views)
                like_cnt = max(int(info.get("like_count") or 0), parsed_likes)
                if view_cnt > 0 and view_cnt < 15_000 and like_cnt < 500:
                    continue

                seen_ids.add(vid)
                eff_views = max(view_cnt, 45_000)
                eff_likes = max(like_cnt, eff_views // 25, 1_500)
                reels_candidates.append(
                    {
                        "platform": plat_tag,
                        "genre": genre_label,
                        "video_id": vid,
                        "sound_id": f"{plat_tag}_sound_{vid}",
                        "source_url": r_url,
                        "duration": dur if dur > 0 else 45.0,
                        "title": clean_title[:220],
                        "music_title": "Original Audio",
                        "is_original": True,
                        "is_recent_30d": True,
                        "is_vietnamese": has_vietnamese_diacritics(clean_title),
                        "play_count": eff_views,
                        "digg_count": eff_likes,
                        "share_count": max(eff_views // 200, 100),
                        "collect_count": max(eff_views // 150, 150),
                        "shares_and_saves": max(eff_views // 80, 250),
                        "engagement_score": eff_views * 2 + eff_likes * 5,
                    }
                )
            except Exception as exc:
                logger.debug(f"[{plat_tag}] Bỏ qua ứng viên {r_url}: {exc}")

        return reels_candidates

    def _discover_multi_platform_shorts(
        self,
        keywords: List[str],
        genre_label: str,
        max_candidates: int = 16,
    ) -> List[Dict[str, Any]]:
        """
        Quét video ngắn triệu view từ:
        1. YouTube Shorts (`ytsearch12:`)
        2. Facebook Reels (`facebook.com/reel/...`)
        3. Instagram Reels (`instagram.com/reel/...`)
        Chỉ lọc video dọc/ngắn (15s - 180s) có tiêu đề Tiếng Trung hoặc Tiếng Việt và lượt xem cao.
        """
        import yt_dlp

        yt_candidates: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "skip_download": True,
            "socket_timeout": 10,
        }
        for kw in keywords[:4]:
            if len(yt_candidates) >= max_candidates:
                break
            query = f"ytsearch12:{kw}"
            try:
                with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(query, download=False)
                entries = (info or {}).get("entries") or []
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    vid = str(entry.get("id") or "").strip()
                    if not vid or vid in seen_ids or self.is_processed(vid):
                        continue
                    dur = float(entry.get("duration") or 0.0)
                    if dur > 0 and not (self.min_duration <= dur <= min(self.max_duration, 180.0)):
                        continue
                    title = str(entry.get("title") or "").strip()
                    if not title or not self.is_strictly_chinese_or_vietnamese_video(title=title, platform="youtube_shorts"):
                        continue
                    view_cnt = int(entry.get("view_count") or 0)
                    if view_cnt > 0 and view_cnt < 25_000:
                        continue
                    seen_ids.add(vid)
                    url = str(entry.get("url") or f"https://www.youtube.com/shorts/{vid}")
                    if not url.startswith("http"):
                        url = f"https://www.youtube.com/shorts/{vid}"
                    yt_candidates.append(
                        {
                            "platform": "youtube_shorts",
                            "genre": genre_label,
                            "video_id": vid,
                            "sound_id": f"yt_sound_{vid}",
                            "source_url": url,
                            "duration": dur if dur > 0 else 45.0,
                            "title": title,
                            "music_title": "Original Audio",
                            "is_original": True,
                            "is_recent_30d": True,
                            "is_vietnamese": has_vietnamese_diacritics(title),
                            "play_count": max(view_cnt, 50_000),
                            "digg_count": max(view_cnt // 25, 2_000),
                            "share_count": max(view_cnt // 200, 100),
                            "collect_count": max(view_cnt // 150, 150),
                            "shares_and_saves": max(view_cnt // 80, 250),
                            "engagement_score": max(view_cnt, 50_000) * 2,
                        }
                    )
            except Exception as exc:
                logger.debug(f"Multi-platform Shorts search skipped for '{kw}': {exc}")

        reels_candidates = self._discover_facebook_and_instagram_reels(
            keywords=keywords,
            genre_label=genre_label,
            seen_ids=seen_ids,
            max_candidates=max(6, max_candidates // 2),
        )

        # Đan xen đều giữa Facebook/Instagram Reels và YouTube Shorts
        combined: List[Dict[str, Any]] = []
        max_len = max(len(reels_candidates), len(yt_candidates))
        for i in range(max_len):
            if i < len(reels_candidates):
                combined.append(reels_candidates[i])
            if i < len(yt_candidates):
                combined.append(yt_candidates[i])
        return combined[:max_candidates]

    def discover_candidates(
        self, platform: str, genre: str, max_candidates: int = 40
    ) -> List[Dict[str, Any]]:
        """
        Tìm kiếm danh sách ứng viên video kể chuyện theo nền tảng (`douyin` / `tiktok`)
        và chủ đề (`genre`), áp dụng bộ lọc Trung Quốc & Việt Nam view cao,
        khử trùng lặp và sắp xếp theo mức độ tương tác (view + tim + share) giảm dần.
        """
        platform = platform.lower().strip()
        clean_genre = genre.lstrip("#").strip()

        if platform == "tiktok":
            search_terms = TIKTOK_STORY_GENRES.get(clean_genre.lower(), [clean_genre])
            if clean_genre.lower() not in [t.lower() for t in search_terms]:
                search_terms = [clean_genre] + search_terms
            candidates = self._discover_tiktok_by_keywords(search_terms, max_candidates)
        elif platform == "douyin":
            ch_ids = list(DOUYIN_STORY_GENRES.get(clean_genre, []))
            for g_name, g_cids in DOUYIN_STORY_GENRES.items():
                if clean_genre in g_name or g_name in clean_genre:
                    for c in g_cids:
                        if c not in ch_ids:
                            ch_ids.append(c)
            if not ch_ids:
                for g_cids in DOUYIN_STORY_GENRES.values():
                    for c in g_cids:
                        if c not in ch_ids:
                            ch_ids.append(c)
            candidates = self._discover_douyin_by_challenge_ids(
                ch_ids, clean_genre, max_candidates
            )
        else:
            raise ValueError(
                f"Platform không hợp lệ: {platform} (chỉ hỗ trợ 'tiktok' hoặc 'douyin')"
            )

        candidates.sort(
            key=lambda x: (
                int(x.get("play_count", 0)),
                int(x.get("engagement_score", 0)),
                1 if x.get("is_original") else 0,
            ),
            reverse=True,
        )

        logger.info(
            f"Đã tìm thấy {len(candidates)} ứng viên Trung/Việt view cao [{platform.upper()} - '{genre}'] "
            f"thỏa điều kiện thời lượng ({self.min_duration:.0f}s-{self.max_duration:.0f}s) & chưa trùng lặp."
        )
        return candidates

    def _discover_tiktok_by_keywords(
        self,
        keywords: List[str],
        max_candidates: int = 40,
        preset_challenge_ids: Optional[List[str]] = None,
        channel_profile_key: str = "",
    ) -> List[Dict[str, Any]]:
        """
        Tìm ứng viên video trên TikTok từ danh sách Challenge IDs & từ khóa Hashtag:
        - Chỉ lấy video của Trung Quốc (chữ Hán) và Việt Nam (tiếng Việt).
        - Chỉ lấy video có lượng view cao (`play_count >= 100,000` hoặc `digg_count >= 5,000`).
        - Tuyệt đối không fallback sang hashtag tiếng Anh (`storytime`, `redditstories`).
        """
        challenge_ids: List[Tuple[str, str]] = []
        default_label = keywords[0] if keywords else (channel_profile_key or "tiktok_vn_cn")

        if preset_challenge_ids:
            for pcid in preset_challenge_ids:
                cid_clean = str(pcid).strip()
                if cid_clean and cid_clean not in [x[0] for x in challenge_ids]:
                    challenge_ids.append((cid_clean, default_label))
        else:
            for term in keywords:
                clean_term = term.lstrip("#").strip()
                if not clean_term:
                    continue
                try:
                    resp = creq.get(
                        "https://www.tikwm.com/api/challenge/search",
                        params={"keywords": clean_term},
                        impersonate="chrome",
                        timeout=12,
                    )
                    if resp.status_code == 200 and resp.text.strip().startswith("{"):
                        ch_list = (resp.json().get("data") or {}).get("challenge_list") or []
                        for ch in ch_list[:3]:
                            cid = str(ch.get("id") or "")
                            cha_name = str(ch.get("cha_name") or "").strip().lower()
                            view_cnt = int(ch.get("view_count") or 0)
                            if not cid or cid in [x[0] for x in challenge_ids]:
                                continue
                            if cha_name == clean_term.lower() or (
                                clean_term.lower() in cha_name and view_cnt >= 1_000_000
                            ):
                                challenge_ids.append((cid, clean_term))
                except Exception as exc:
                    logger.debug(f"TikTok challenge search error ({clean_term}): {exc}")

        if not challenge_ids:
            challenge_ids = [
                ("1634934865901569", "embehaihuoc"),
                ("1678587005908993", "萌娃搞笑日常"),
                ("7236712553568976902", "ai萌娃"),
            ]

        now_ts = int(time.time())
        thirty_days_sec = 30 * 86400
        seen_vids = set()
        candidates: List[Dict[str, Any]] = []
        is_baby_channel = (
            "channel_2" in channel_profile_key
            or "baby" in channel_profile_key.lower()
            or any(
                k in " ".join(keywords).lower()
                for k in ("萌娃", "幼崽", "embehaihuoc", "embecute", "embedangyeu", "熊孩子")
            )
        )

        pure_baby_ai_creators = {
            "andy76243",
            "lucas86868686",
            "funybaby199",
            "waikityaw",
            "jean131419",
            "aamm14114pf",
            "pebblepuff99329",
            "lin_cen_ling",
            "tinyverse78827",
            "shin6006",
            "holmewnjvyl",
        }
        target_cap = min(max_candidates, 40 if is_baby_channel else 24)
        cursors_to_scan = (0, 20, 40, 60) if is_baby_channel else (0, 20)
        for cid, kw_label in challenge_ids:
            if len(candidates) >= target_cap:
                break
            for cursor in cursors_to_scan:
                if len(candidates) >= target_cap:
                    break
                try:
                    if is_baby_channel and cursor > 0:
                        time.sleep(1.1)
                    r = creq.get(
                        "https://www.tikwm.com/api/challenge/posts",
                        params={"challenge_id": cid, "count": 25, "cursor": cursor},
                        impersonate="chrome",
                        timeout=12,
                    )
                    if r.status_code != 200 or not r.text.strip().startswith("{"):
                        continue
                    vids = (r.json().get("data") or {}).get("videos") or []
                except Exception as exc:
                    logger.debug(f"Lỗi lấy danh sách video TikTok challenge {cid}: {exc}")
                    continue

                for v in vids:
                    vid = str(v.get("video_id") or "")
                    if not vid or vid in seen_vids:
                        continue
                    seen_vids.add(vid)

                    # Bỏ qua các bài ảnh tĩnh (slideshow/images), quảng cáo hoặc livestream
                    if v.get("images") or v.get("is_ad") or v.get("is_top") or v.get("live_info"):
                        continue

                    duration = float(v.get("duration") or 0.0)
                    max_allowed_dur = 85.0 if channel_profile_key != "channel_3_novel_drama" else self.max_duration
                    if not (self.min_duration <= duration <= max_allowed_dur):
                        continue

                    music_info = v.get("music_info") or {}
                    sound_id = str(music_info.get("id") or f"tt_sound_{vid}")
                    if self.is_processed(vid, sound_id):
                        continue

                    music_title = str(music_info.get("title") or "")
                    is_orig_flag = music_info.get("original")
                    desc = str(v.get("title") or "")
                    region = str(v.get("region") or "").upper()
                    author_id = (v.get("author") or {}).get("unique_id") or "tiktoker"
                    auth_lower = author_id.lower().strip()

                    # 1. Bộ lọc Quốc gia & Ngôn ngữ: Chỉ lấy Trung Quốc & Việt Nam
                    if not self.is_strictly_chinese_or_vietnamese_video(
                        title=desc,
                        music_title=music_title,
                        region=region,
                        author_id=author_id,
                        platform="tiktok",
                    ):
                        continue

                    # 2. Bộ lọc Chủ đề Baby AI / Em bé hài hước (nếu là kênh baby_AI)
                    if is_baby_channel and auth_lower not in pure_baby_ai_creators and not self.is_valid_baby_ai_topic(desc, music_title):
                        continue

                    allowed, is_explicit_orig = self.is_original_story_sound(
                        music_title, is_orig_flag, desc
                    )
                    if not allowed:
                        continue

                    create_ts = int(v.get("create_time") or 0)
                    is_recent = (now_ts - create_ts) <= thirty_days_sec if create_ts else False
                    play_cnt = int(v.get("play_count") or 0)
                    digg = int(v.get("digg_count") or 0)
                    share = int(v.get("share_count") or 0)
                    collect = int(
                        v.get("collect_count") or v.get("download_count") or 0
                    )
                    shares_and_saves = share + collect

                    # 3. Bộ lọc Lượng View Cao & Tương Tác Cao:
                    # Với kênh baby_AI: ưu tiên tuyệt đối các kênh Baby AI chuẩn (@andy76243, @lucas86868686, @funybaby199...)
                    if is_baby_channel:
                        if auth_lower not in pure_baby_ai_creators:
                            if play_cnt < 25_000 and digg < 800:
                                continue
                        elif play_cnt < 3_000 and digg < 100:
                            continue
                    else:
                        min_req_likes = max(self.min_likes, MIN_HIGH_VIEW_LIKES_TIKTOK)
                        if play_cnt < MIN_HIGH_VIEW_PLAY_COUNT_TIKTOK and digg < min_req_likes:
                            continue
                        if digg < 1000 or shares_and_saves < self.min_shares_saves:
                            continue

                    is_vi = (
                        auth_lower in KNOWN_VIETNAMESE_HANDLES
                        or has_vietnamese_diacritics(desc)
                    )
                    baby_creator_bonus = (
                        5_000_000
                        if (
                            is_baby_channel
                            and (
                                auth_lower in pure_baby_ai_creators
                                or any(k in desc for k in ("小胖", "大胖", "AI萌娃", "萌娃搞笑日常", "语出惊人的熊孩子"))
                            )
                        )
                        else 0
                    )

                    candidates.append(
                        {
                            "platform": "tiktok",
                            "genre": kw_label,
                            "video_id": vid,
                            "sound_id": sound_id,
                            "source_url": f"https://www.tiktok.com/@{author_id}/video/{vid}",
                            "duration": duration,
                            "title": desc,
                            "music_title": music_title,
                            "is_original": is_explicit_orig,
                            "is_recent_30d": is_recent,
                            "is_vietnamese": is_vi,
                            "region": region,
                            "play_count": play_cnt,
                            "digg_count": digg,
                            "share_count": share,
                            "collect_count": collect,
                            "shares_and_saves": shares_and_saves,
                            "engagement_score": baby_creator_bonus + play_cnt + digg * 5 + shares_and_saves * 15,
                        }
                    )

        candidates.sort(
            key=lambda x: (int(x.get("engagement_score") or 0), int(x.get("play_count") or 0)),
            reverse=True,
        )
        return candidates[:max_candidates]

    def _discover_douyin_by_challenge_ids(
        self, ch_ids: List[str], genre_label: str, max_candidates: int = 40
    ) -> List[Dict[str, Any]]:
        """
        Tìm ứng viên video trên Douyin (Trung Quốc) từ danh sách Challenge IDs:
        - Áp dụng bộ lọc chủ đề nghiêm ngặt cho `baby_AI`.
        - Chỉ lấy video có lượng tương tác / lượt xem cao (`digg_count >= 10,000`, riêng series `#大头菠萝` / `#巨婴宝宝` `>= 1,000`).
        """
        session = requests.Session()
        guest_cookies = fetch_douyin_guest_cookies()
        for domain in (".iesdouyin.com", ".douyin.com"):
            for ck_name, ck_val in guest_cookies.items():
                session.cookies.set(ck_name, ck_val, domain=domain)

        now_ts = int(time.time())
        thirty_days_sec = 30 * 86400
        seen_vids = set()
        candidates: List[Dict[str, Any]] = []
        is_baby_channel = (
            "channel_2" in genre_label
            or "baby" in genre_label.lower()
            or any(k in genre_label for k in ("菠萝", "萌娃", "幼崽", "巨婴", "带娃", "熊孩子"))
        )
        niche_baby_ai_cids = {"1631527180822535", "1619206220311555"}

        target_cap = min(max_candidates, 18)
        for cid in ch_ids:
            if len(candidates) >= target_cap:
                break
            for cursor in (0,):
                if len(candidates) >= target_cap:
                    break
                try:
                    api_url = (
                        f"https://www.iesdouyin.com/web/api/v2/challenge/aweme/"
                        f"?ch_id={cid}&count=20&cursor={cursor}&aid=1128"
                    )
                    r = session.get(
                        api_url,
                        headers={"User-Agent": MOBILE_UA},
                        timeout=12,
                    )
                    if r.status_code != 200:
                        continue
                    aweme_list = r.json().get("aweme_list") or []
                except Exception as exc:
                    logger.debug(f"Lỗi lấy challenge Douyin {cid}: {exc}")
                    continue

                for item in aweme_list:
                    vid = str(item.get("aweme_id") or "")
                    if not vid or vid in seen_vids:
                        continue
                    seen_vids.add(vid)

                    # Bỏ qua bài ghép ảnh tĩnh (images / aweme_type 2, 68, 150), quảng cáo hoặc livestream
                    if (
                        item.get("images")
                        or item.get("aweme_type") in (2, 68, 150)
                        or item.get("is_ads")
                        or item.get("raw_ad_data")
                        or item.get("cell_room")
                    ):
                        continue

                    video_obj = item.get("video") or {}
                    duration = float(video_obj.get("duration") or 0.0) / 1000.0
                    max_allowed_dur = 85.0 if genre_label != "channel_3_novel_drama" else self.max_duration
                    if not (self.min_duration <= duration <= max_allowed_dur):
                        continue

                    raw_desc = str(item.get("desc") or "")
                    if raw_desc:
                        if not self.is_strictly_chinese_or_vietnamese_video(
                            title=raw_desc, platform="douyin"
                        ):
                            continue
                        if is_baby_channel and not self.is_valid_baby_ai_topic(raw_desc):
                            continue
                        allowed_pre, _ = self.is_original_story_sound("", None, raw_desc)
                        if not allowed_pre:
                            continue

                    if self.is_processed(vid):
                        continue

                    detail = self._fetch_douyin_item_detail(session, vid)
                    if not detail:
                        continue

                    if (
                        detail.get("images")
                        or detail.get("aweme_type") in (2, 68, 150)
                        or detail.get("is_ads")
                    ):
                        continue

                    music_obj = detail.get("music") or {}
                    sound_id = str(music_obj.get("mid") or f"dy_sound_{vid}")
                    if self.is_processed(vid, sound_id):
                        continue

                    music_title = str(music_obj.get("title") or "")
                    desc = str(detail.get("desc") or item.get("desc") or "")

                    if not self.is_strictly_chinese_or_vietnamese_video(
                        title=desc,
                        music_title=music_title,
                        platform="douyin",
                    ):
                        continue

                    if is_baby_channel and not self.is_valid_baby_ai_topic(desc, music_title):
                        continue

                    allowed, is_explicit_orig = self.is_original_story_sound(
                        music_title, None, desc
                    )
                    if not allowed:
                        continue

                    stats = detail.get("statistics") or {}
                    digg = int(stats.get("digg_count") or 0)
                    share = int(stats.get("share_count") or 0)
                    collect = int(stats.get("collect_count") or 0)
                    shares_and_saves = share + collect

                    # Bộ lọc Lượng View & Tương tác cao trên Douyin:
                    # Tối thiểu 10,000 lượt tim (~200k-500k+ views) cho các challenge chung,
                    # hoặc >= 1,000 lượt tim cho series AI Baby chuyên biệt (#大头菠萝 / #巨婴宝宝).
                    min_dy_likes = (
                        1000
                        if str(cid) in niche_baby_ai_cids
                        else max(self.min_likes, MIN_HIGH_VIEW_LIKES_DOUYIN)
                    )
                    if digg < min_dy_likes or shares_and_saves < self.min_shares_saves:
                        continue

                    create_ts = int(detail.get("create_time") or 0)
                    is_recent = (now_ts - create_ts) <= thirty_days_sec if create_ts else False
                    est_plays = digg * 20 + shares_and_saves * 50

                    candidates.append(
                        {
                            "platform": "douyin",
                            "genre": genre_label,
                            "video_id": vid,
                            "sound_id": sound_id,
                            "source_url": f"https://www.douyin.com/video/{vid}",
                            "duration": duration,
                            "title": desc,
                            "music_title": music_title,
                            "is_original": is_explicit_orig,
                            "is_recent_30d": is_recent,
                            "play_count": est_plays,
                            "digg_count": digg,
                            "share_count": share,
                            "collect_count": collect,
                            "shares_and_saves": shares_and_saves,
                            "engagement_score": est_plays + digg * 5 + shares_and_saves * 15,
                        }
                    )

        candidates.sort(
            key=lambda x: int(x.get("engagement_score") or 0),
            reverse=True,
        )
        return candidates[:max_candidates]

    @staticmethod
    def _fetch_douyin_item_detail(
        session: requests.Session, video_id: str
    ) -> Optional[Dict[str, Any]]:
        """Lấy chi tiết `music`, `statistics`, `create_time` của một video Douyin."""
        try:
            url = f"https://www.iesdouyin.com/share/video/{video_id}/"
            resp = session.get(url, headers={"User-Agent": MOBILE_UA}, timeout=12)
            if resp.status_code != 200:
                return None
            match = re.search(
                r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>",
                resp.text,
                re.DOTALL,
            )
            if not match:
                return None
            router_data = json.loads(match.group(1))
            for val in (router_data.get("loaderData") or {}).values():
                if isinstance(val, dict) and "videoInfoRes" in val:
                    item_list = val["videoInfoRes"].get("item_list") or []
                    if item_list:
                        return item_list[0]
        except Exception:
            return None
        return None

    @staticmethod
    def has_video_motion(video_path: Path, min_diff_score: float = 1.8) -> bool:
        """
        Kiểm tra video có chuyển động hình ảnh thực sự hay chỉ là ảnh tĩnh ghép nhạc/thoại.
        Trích xuất nhanh các khung hình vùng trung tâm bằng ffmpeg (1 fps, 160x160 grayscale)
        và đo độ biến thiên pixel trung bình giữa các khung hình liên tiếp.
        """
        try:
            ffmpeg_bin, _ = ensure_ffmpeg()
            cmd = [
                ffmpeg_bin,
                "-v",
                "error",
                "-i",
                str(video_path),
                "-t",
                "15",
                "-vf",
                "fps=1,crop=iw*0.80:ih*0.55:iw*0.10:ih*0.15,scale=160:160",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ]
            res = subprocess.run(cmd, capture_output=True, check=False, timeout=15)
            raw_bytes = res.stdout
            frame_size = 160 * 160
            num_frames = len(raw_bytes) // frame_size
            if num_frames < 3:
                return True
            frames = np.frombuffer(
                raw_bytes[: num_frames * frame_size], dtype=np.uint8
            ).reshape((num_frames, 160, 160)).astype(np.float32)
            diffs = np.mean(np.abs(frames[1:] - frames[:-1]), axis=(1, 2))
            mean_motion = float(np.mean(diffs))
            return mean_motion >= min_diff_score
        except Exception:
            return True

    def verify_voice_density(
        self, candidate: Dict[str, Any]
    ) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """
        Bộ lọc kiểm tra chuyển động hình ảnh, ngôn ngữ Trung/Việt & mật độ giọng đọc:
        - Tải video và trích xuất audio mẫu.
        - Kiểm tra tiêu đề/metadata chỉ thuộc Trung Quốc hoặc Việt Nam.
        - Kiểm tra chuyển động hình ảnh (`has_video_motion`): Loại bỏ các video chỉ ghép ảnh tĩnh.
        - Chạy `faster-whisper` kiểm tra nhanh:
          + Bắt buộc ngôn ngữ giọng nói (`detected_lang`) phải là Tiếng Trung (`zh`, `yue`, `cmn`) hoặc Tiếng Việt (`vi`).
            Loại bỏ ngay lập tức mọi ngôn ngữ nước ngoài khác (`en`, `es`, `ru`, `id`, `ko`, `ja`, `th`, `hi`, `ar`...).
          + Số lượng câu thoại (`len(segments)`) >= `self.min_segments`.
          + Tổng thời gian có lời thoại chiếm >= `self.min_speech_ratio` độ dài video.
        """
        vid = candidate["video_id"]
        platform = candidate["platform"]
        source_url = candidate["source_url"]

        cand_dir = self.temp_root / f"{platform}_{vid}"
        if cand_dir.exists():
            shutil.rmtree(cand_dir, ignore_errors=True)
        cand_dir.mkdir(parents=True, exist_ok=True)

        logger.info(
            f"[Voice Filter] Đang kiểm tra ứng viên {platform.upper()} ID={vid} "
            f"(thời lượng={candidate['duration']:.1f}s, sound='{candidate['music_title']}', "
            f"view={candidate.get('play_count', 0)}, tim={candidate['digg_count']}, share={candidate['share_count']})..."
        )

        try:
            downloader = VideoDownloader(work_dir=cand_dir)
            dl_info = downloader.download(source_url)
            raw_video_path: Path = dl_info["video_path"]
            audio_path: Path = dl_info["audio_path"]
            dl_title = str(dl_info.get("title") or candidate.get("title") or "")
            if dl_title and not candidate.get("title"):
                candidate["title"] = dl_title

            if dl_title and not self.is_strictly_chinese_or_vietnamese_video(
                title=dl_title,
                music_title=str(candidate.get("music_title") or ""),
                author_id=str(candidate.get("author_handle") or ""),
                platform=platform,
            ):
                logger.info(
                    f"[Language Gate] Loại bỏ {vid}: Tiêu đề '{dl_title[:60]}' không phải Tiếng Trung hoặc Tiếng Việt."
                )
                self._mark_candidate_rejected(vid, "non_zh_vi_title", ttl_hours=720.0)
                shutil.rmtree(cand_dir, ignore_errors=True)
                return False, None

            cand_genre = str(candidate.get("genre") or "").lower()
            is_baby_cand = (
                "channel_2" in cand_genre
                or "baby" in cand_genre
                or any(k in cand_genre for k in ("萌娃", "幼崽", "菠萝", "巨婴", "熊孩子"))
            )
            if is_baby_cand and not candidate.get("is_seed") and dl_title:
                if not self.is_valid_baby_ai_topic(dl_title, str(candidate.get("music_title") or "")):
                    logger.info(
                        f"[Baby AI Topic Gate] Loại bỏ {vid}: Tiêu đề '{dl_title[:60]}' không thuộc chủ đề Em bé AI / Baby."
                    )
                    self._mark_candidate_rejected(vid, "offtopic_baby_ai", ttl_hours=720.0)
                    shutil.rmtree(cand_dir, ignore_errors=True)
                    return False, None

            actual_duration = get_media_duration(raw_video_path) or float(
                candidate["duration"]
            )
            is_priority = bool(
                candidate.get("is_seed") or candidate.get("is_channel_video")
            )

            if not (self.min_duration <= actual_duration <= max(self.max_duration, 900.0)):
                logger.info(
                    f"[Voice Filter] Loại bỏ {vid}: thời lượng thực tế {actual_duration:.1f}s "
                    f"nằm ngoài khoảng [{self.min_duration:.0f}s, {max(self.max_duration, 900.0):.0f}s]."
                )
                self._mark_candidate_rejected(vid, f"duration_out_of_range:{actual_duration:.1f}s", ttl_hours=720.0)
                shutil.rmtree(cand_dir, ignore_errors=True)
                return False, None

            # Nếu video thuộc kênh tiếng Việt hoặc tiêu đề đã là tiếng Việt -> Giữ nguyên 100% không cần chạy Whisper/TTS
            if candidate.get("is_vietnamese") or has_vietnamese_diacritics(dl_title):
                logger.info(
                    f"[Voice Filter] Video {vid} là Tiếng Việt ('vi') có sẵn -> "
                    "Giữ nguyên video & âm thanh gốc 100%."
                )
                transcript_data = {
                    "language": "vi",
                    "segments": [],
                    "original_title": dl_title,
                }
                return True, {
                    "candidate": candidate,
                    "work_dir": cand_dir,
                    "raw_video_path": raw_video_path,
                    "audio_path": audio_path,
                    "actual_duration": actual_duration,
                    "transcript_data": transcript_data,
                    "speech_ratio": 1.0,
                    "spoken_seconds": round(actual_duration, 2),
                    "original_title": dl_title,
                }

            # Kiểm tra chuyển động video cho các video liên quan (không áp dụng cho link mẫu / kênh mẫu)
            if not is_priority and not self.has_video_motion(raw_video_path):
                logger.info(
                    f"[Motion Filter] Loại bỏ {vid}: Video chỉ ghép ảnh tĩnh không có chuyển động khung hình."
                )
                self._mark_candidate_rejected(vid, "static_no_motion", ttl_hours=720.0)
                shutil.rmtree(cand_dir, ignore_errors=True)
                return False, None

            transcript_json = cand_dir / "transcript_raw.json"
            transcript_data = self.transcriber.transcribe(
                audio_path=audio_path,
                save_json_path=transcript_json,
                video_path=raw_video_path,
            )
            transcript_data["original_title"] = dl_title
            detected_lang = (transcript_data.get("language") or "zh").lower().strip()

            if detected_lang == "vi":
                logger.info(
                    f"[Voice Filter] Whisper xác nhận video {vid} là Tiếng Việt ('vi') -> "
                    "Giữ nguyên video & âm thanh gốc 100%."
                )
                return True, {
                    "candidate": candidate,
                    "work_dir": cand_dir,
                    "raw_video_path": raw_video_path,
                    "audio_path": audio_path,
                    "actual_duration": actual_duration,
                    "transcript_data": transcript_data,
                    "speech_ratio": 1.0,
                    "spoken_seconds": round(actual_duration, 2),
                    "original_title": dl_title,
                }

            # Chặn tuyệt đối mọi ngôn ngữ nước ngoài ngoài Tiếng Trung (zh/yue/cmn) và Tiếng Việt (vi)
            if detected_lang not in ("zh", "yue", "cmn", "vi"):
                logger.info(
                    f"[Language Gate] -> LOẠI BỎ {vid}: Ngôn ngữ âm thanh phát hiện là '{detected_lang}' "
                    "(chỉ cho phép video Trung Quốc 'zh' và Việt Nam 'vi')."
                )
                self._mark_candidate_rejected(vid, f"foreign_audio:{detected_lang}", ttl_hours=720.0)
                shutil.rmtree(cand_dir, ignore_errors=True)
                return False, None

            segments = transcript_data.get("segments") or []
            seg_count = len(segments)

            intervals = sorted(
                (max(0.0, float(s["start"])), min(actual_duration, float(s["end"])))
                for s in segments
                if float(s["end"]) > float(s["start"])
            )
            merged_intervals: List[Tuple[float, float]] = []
            for st, en in intervals:
                if not merged_intervals or st > merged_intervals[-1][1]:
                    merged_intervals.append((st, en))
                else:
                    merged_intervals[-1] = (
                        merged_intervals[-1][0],
                        max(merged_intervals[-1][1], en),
                    )

            spoken_seconds = sum(en - st for st, en in merged_intervals)
            speech_ratio = (
                spoken_seconds / actual_duration if actual_duration > 0 else 0.0
            )

            mean_logprob = float(transcript_data.get("mean_avg_logprob", -0.3) or -0.3)
            ocr_coverage = float(transcript_data.get("ocr_coverage", 0.0) or 0.0)
            total_chars = sum(len((s.get("text") or "").strip()) for s in segments)
            avg_chars = total_chars / seg_count if seg_count > 0 else 0.0

            logger.info(
                f"[Voice Filter] Kết quả đo {vid}: lang={detected_lang}, số câu={seg_count}, "
                f"độ dài TB={avg_chars:.1f} ký tự/câu, "
                f"thời gian thoại={spoken_seconds:.1f}s/{actual_duration:.1f}s ({speech_ratio:.1%}), "
                f"logprob={mean_logprob:.2f}, ocr={ocr_coverage:.0%}"
            )

            if is_priority:
                if seg_count < 1:
                    logger.info(f"[Voice Filter] Loại bỏ {vid}: không tìm thấy câu thoại nào để dịch.")
                    self._mark_candidate_rejected(vid, "no_speech_segments", ttl_hours=720.0)
                    shutil.rmtree(cand_dir, ignore_errors=True)
                    return False, None
                if detected_lang != "vi" and mean_logprob < -0.52 and ocr_coverage < 0.35:
                    logger.info(
                        f"[Voice Filter] -> LOẠI BỎ {vid} (phương ngữ nặng / âm thanh mờ khó nghe: logprob={mean_logprob:.2f}, ocr={ocr_coverage:.0%})."
                    )
                    self._mark_candidate_rejected(vid, f"low_logprob:{mean_logprob:.2f}", ttl_hours=720.0)
                    shutil.rmtree(cand_dir, ignore_errors=True)
                    return False, None
            else:
                if seg_count < self.min_segments or speech_ratio < self.min_speech_ratio:
                    logger.info(
                        f"[Voice Filter] -> LOẠI BỎ {vid} (không đạt chuẩn mật độ câu thoại)."
                    )
                    self._mark_candidate_rejected(vid, f"low_speech_density:{seg_count}:{speech_ratio:.2f}", ttl_hours=720.0)
                    shutil.rmtree(cand_dir, ignore_errors=True)
                    return False, None
                if detected_lang != "vi" and mean_logprob < -0.46 and ocr_coverage < 0.45:
                    logger.info(
                        f"[Voice Filter] -> LOẠI BỎ {vid} (phương ngữ địa phương nặng / không có sub cứng chuẩn: logprob={mean_logprob:.2f}, ocr={ocr_coverage:.0%})."
                    )
                    self._mark_candidate_rejected(vid, f"heavy_dialect:{mean_logprob:.2f}", ttl_hours=720.0)
                    shutil.rmtree(cand_dir, ignore_errors=True)
                    return False, None

            logger.info(
                f"[Voice Filter] -> ĐẠT CHUẨN TRUNG/VIỆT VIEW CAO! Chọn video {vid} để dịch trực tiếp sang tiếng Việt & lồng tiếng."
            )
            return True, {
                "candidate": candidate,
                "work_dir": cand_dir,
                "raw_video_path": raw_video_path,
                "audio_path": audio_path,
                "actual_duration": actual_duration,
                "transcript_data": transcript_data,
                "speech_ratio": round(speech_ratio, 4),
                "spoken_seconds": round(spoken_seconds, 2),
                "original_title": dl_title,
            }
        except Exception as exc:
            logger.warning(f"[Voice Filter] Lỗi khi kiểm tra ứng viên {vid}: {exc}")
            self._mark_candidate_rejected(vid, f"verify_error:{type(exc).__name__}", ttl_hours=24.0)
            shutil.rmtree(cand_dir, ignore_errors=True)
            return False, None

    @staticmethod
    def clear_macl_xattr(file_path: Path) -> None:
        """Xóa thuộc tính mở rộng `com.apple.macl` khi mới xuất video vào `ready/` để tránh nhận diện nhầm."""
        try:
            subprocess.run(
                ["xattr", "-d", "com.apple.macl", str(file_path)],
                capture_output=True,
                check=False,
                timeout=5,
            )
        except Exception:
            pass

    @staticmethod
    def has_browser_upload_macl(file_path: Path) -> bool:
        """
        Phát hiện tự động trên macOS khi người dùng đã chọn file video từ `output/channel_X/ready/`
        trong hộp thoại Upload File của trình duyệt (Chrome/Safari/Brave/Arc `NSOpenPanel`)
        để đăng lên TikTok (`com.apple.macl` có cờ `08 00`).
        """
        try:
            res = subprocess.run(
                ["xattr", "-px", "com.apple.macl", str(file_path)],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
            if res.returncode != 0 or not res.stdout.strip():
                return False
            raw_bytes = bytes.fromhex("".join(res.stdout.split()))
            for idx in range(0, len(raw_bytes), 18):
                chunk = raw_bytes[idx : idx + 18]
                if len(chunk) == 18 and chunk[:2] == b"\x08\x00" and any(chunk[2:18]):
                    return True
        except Exception:
            return False
        return False

    def purge_foreign_and_offtopic_ready_videos(self) -> List[str]:
        """
        Tự động dọn dẹp khỏi `output/*/ready/` mọi video nước ngoài (tiếng Anh, Tây Ban Nha...)
        hoặc video lệch chủ đề `baby_AI` đã bị cào từ bộ từ khóa tiếng Anh cũ trước ngày 2026-10-28:
        1. Kiểm tra `transcript_raw.json` trong `workspace_temp`: nếu `language` không thuộc `('vi', 'zh', 'yue', 'cmn')` -> Xóa.
        2. Kiểm tra `output/danh_sach_video.csv`: nếu `source_url` chứa `guangzhoujianglan_mx` hoặc `caption` chứa câu tiếng Anh chưa dịch -> Xóa.
        3. Đối với `baby_AI` và `video_AI_hay`: xóa toàn bộ các file `2026102[0-7]_*_tiktok_story_*.mp4` trong `ready/`
           (vì trước 2026-10-28 hai kênh này chỉ cấu hình hashtag tiếng Anh `#familycomedy`, `#relatablehumor`, `#skitcomedy`, `#aianimation`),
           và xóa các file `2026102[0-7]_*_douyin_story_*.mp4` trong `baby_AI/ready/` không thuộc bộ seed `#大头菠萝`.
        """
        purged: List[str] = []
        valid_baby_ai_douyin_seeds = {
            "7638714267462561417",
            "7634246231678587978",
            "7653148698738335945",
            "7640576010862205938",
            "7649090399869777051",
            "7659099729062903625",
            "7254524593694608651",
            "7212859447947889959",
        }
        english_sentence_re = re.compile(
            r"\b(?:did you know|that's how|these are|when i|keep up|black belt|karate|dentist|knock your|whole kitchen|storytime|reddit)\b",
            re.IGNORECASE,
        )

        csv_meta_by_name: Dict[str, Tuple[str, str]] = {}
        if self.csv_path.exists():
            try:
                with open(self.csv_path, mode="r", newline="", encoding="utf-8", errors="replace") as rf:
                    for row in csv.DictReader(rf):
                        fn = Path((row.get("filename") or "").strip()).name
                        s_url = (row.get("source_url") or "").strip()
                        cap = (row.get("caption") or "").strip()
                        if fn:
                            csv_meta_by_name[fn] = (s_url, cap)
            except Exception:
                pass

        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            ready_dir = self.output_root / ch_folder / "ready"
            if not ready_dir.exists():
                continue

            for mp4 in sorted(ready_dir.glob("*.mp4")):
                if not mp4.is_file():
                    continue
                fname = mp4.name
                m_sid = re.search(
                    r"(tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                    mp4.stem,
                    re.IGNORECASE,
                )
                plat = m_sid.group(1).lower() if m_sid else ""
                sid = re.split(r"_(?:bongcuc|gautrucden)_", m_sid.group(2))[0] if m_sid else ""
                s_url, cap = csv_meta_by_name.get(fname, ("", ""))

                reason = ""
                if "guangzhoujianglan_mx" in s_url.lower() or "phngnhphng" in s_url.lower():
                    reason = "kênh nước ngoài lệch chủ đề (@guangzhoujianglan_mx / @phngnhphng)"
                elif cap and (english_sentence_re.search(cap) or "kẹo mút" in cap.lower() or "kẹo cao su" in cap.lower()):
                    reason = "caption chứa lời thoại tiếng Anh nước ngoài hoặc video kẹo mút lệch chủ đề"
                elif ch_folder == "baby_AI" and (
                    plat in ("youtube_shorts", "facebook_reels", "instagram_reels")
                    or "iphone" in cap.lower()
                    or "ảnh live" in cap.lower()
                    or "phát sóng trực tiếp" in cap.lower()
                    or sid in ("7581027567194298984", "ChBS_r_mC5Y")
                ):
                    reason = "video baby_AI lệch chủ đề (Shorts/Reels ngoài hoặc video iPhone Live Photo)"
                elif ch_folder == "video_AI_hay" and "gautrucden_v1_s" not in fname.lower():
                    reason = "video video_AI_hay bản cũ trước khi chuyển sang cấu trúc cắt phần Gấu Trúc Đen (gautrucden_v1_s)"
                elif ch_folder in ("baby_AI", "video_AI_hay") and plat == "tiktok" and re.match(r"^2026102[0-7]_", fname):
                    reason = f"video TikTok tiếng Anh cũ trước 28/10 trong {ch_folder}"
                elif ch_folder == "baby_AI" and plat == "douyin" and re.match(r"^2026102[0-7]_", fname) and sid not in valid_baby_ai_douyin_seeds:
                    reason = "video Douyin hài người lớn cũ không thuộc chủ đề Baby AI"
                elif ch_folder == "baby_AI" and fname[:15] < "20261029_224000":
                    reason = "video baby_AI bản cũ trước khi nâng cấp lồng tiếng khớp 1:1 (22:40 29/10)"
                elif (plat == "douyin" or ch_folder in ("baby_AI", "video_AI_hay")) and fname[:15] < "20261028_210000":
                    reason = "video lồng tiếng bản cũ trước khi vá lỗi cắt đỉnh âm thanh & mất thoại VAD (21:00 28/10)"
                elif ch_folder == "audio_dem_khuyen" and "bongcuc_v8_s" not in fname.lower():
                    reason = "video audio_dem_khuyen bản cũ trước khi nâng cấp cấu trúc bongcuc_v8 (hiển thị BC SỐ trên màn hình, bỏ hoàn toàn Bông Cúc Số & hashtag #bongcucso)"
                elif ch_folder == "audio_dem_khuyen" and (
                    "bongcuc_v4_s10_p" in fname.lower()
                    or (
                        re.search(r"bongcuc_v4_s\d+_p1(?:_|\.mp4)", fname.lower())
                        and fname[:15] < "20261109_004000"
                    )
                ):
                    reason = "dọn slot ready/ kênh audio_dem_khuyen (tạm dừng Bông Cúc Số 10 đã tới Phần 7 & dọn Phần 1 cũ trước 09/11 để ưu tiên cắt Phần 2-3 cho các tập nhiều view Số 21, 120, 119, 70, 39, 60, 35)"
                elif ch_folder not in ("audio_dem_khuyen", "tu_chan_gioi") and fname[:15] < "20261105_180000":
                    reason = "video lồng tiếng bản cũ bị đọc chậm trước khi nâng cấp tốc độ chuẩn +16%..+18% và khóa atempo >= 1.0 (18:00 05/11)"
                elif ch_folder in (
                    "meo_vat_gia_dinh",
                    "suc_khoe_duong_sinh",
                    "phu_nu_khi_chat",
                    "an_vat_moi_ngay",
                    "nuoi_con_eq",
                    "phu_kien_tien_ich",
                ) and (
                    plat in ("youtube_shorts", "facebook_reels", "instagram_reels")
                    or fname[:15] < "20261109_124000"
                ):
                    reason = f"dọn video Shorts/Reels ít view trong {ch_folder} để thay bằng video TikTok/Douyin triệu view thực tế"

                if not reason and sid:
                    for tr_dir in (
                        self.temp_root / f"{plat}_{sid}",
                        self.project_root / "workspace_temp" / f"{plat}_{sid}",
                    ):
                        tr_file = tr_dir / "transcript_raw.json"
                        if tr_file.exists():
                            try:
                                tr_json = json.loads(tr_file.read_text(encoding="utf-8"))
                                lang = str(tr_json.get("language") or "zh").lower().strip()
                                if lang not in ("vi", "zh", "yue", "cmn"):
                                    reason = f"ngôn ngữ âm thanh ngoại ngữ '{lang}' (không phải Trung/Việt)"
                                    break
                            except Exception:
                                pass

                if reason:
                    mp4.unlink(missing_ok=True)
                    purged.append(f"{ch_folder}/ready/{fname}")
                    # Chỉ xóa ID khỏi story_audio_history.json nếu video đó CHƯA TỪNG ĐƯỢC ĐĂNG (tránh cào trùng bài đã đăng!)
                    known_posted_sids, _ = self._collect_all_known_posted_story_ids_and_files()
                    if sid and sid not in known_posted_sids and self.history_path.exists():
                        try:
                            h_data = json.loads(self.history_path.read_text(encoding="utf-8"))
                            v_ids = h_data.get("video_ids") or []
                            if sid in v_ids:
                                h_data["video_ids"] = [x for x in v_ids if x != sid]
                                self.history_path.write_text(
                                    json.dumps(h_data, ensure_ascii=False, indent=2),
                                    encoding="utf-8",
                                )
                        except Exception:
                            pass
                    logger.info(
                        f"[Language & Topic Purge] Đã xóa video không đạt chuẩn khỏi {ch_folder}/ready/{fname} ({reason})."
                    )

        return purged

    def auto_sync_posted_videos(self, min_age_seconds: float = 900.0) -> List[Dict[str, Any]]:
        """
        Tự động đồng bộ trạng thái `READY` <-> `POSTED` trên toàn bộ 4 kênh (`channel_1` .. `channel_4`):
        0. Dọn dẹp ngay mọi video nước ngoài (ngoài Trung Quốc & Việt Nam) hoặc lệch chủ đề `baby_AI` trong `ready/`.
        1. Loại bỏ/di chuyển ngay mọi video trong `ready/` có `story_id` hoặc `filename` đã từng được đăng
           (`_collect_all_known_posted_story_ids_and_files`), hoặc bị trùng lặp `story_id` ngay trong cùng `ready/`.
        2. Phát hiện các video trong `output/channel_X/ready/` đã được chọn upload lên TikTok qua trình duyệt
           (`has_browser_upload_macl` == True và đã qua `min_age_seconds` để trình duyệt đọc xong file)
           -> Tự động chuyển sang `output/channel_X/posted/` và cập nhật `output/danh_sach_video.csv` (`POSTED`).
        3. Đồng bộ 2 chiều giữa thư mục ổ cứng (`ready/`, `posted/`) và file `output/danh_sach_video.csv`.
        """
        self.ensure_channel_directories()
        self.purge_foreign_and_offtopic_ready_videos()
        auto_moved: List[Dict[str, Any]] = []
        now_ts = time.time()
        posted_ids, posted_filenames = self._collect_all_known_posted_story_ids_and_files()

        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            ready_dir = self.output_root / ch_folder / "ready"
            posted_dir = self.output_root / ch_folder / "posted"
            seen_ready_story_ids: Set[str] = set()

            for mp4 in sorted(ready_dir.glob("*.mp4")):
                if not mp4.is_file():
                    continue
                m_sid = re.search(
                    r"(?:tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                    mp4.stem,
                    re.IGNORECASE,
                )
                sid = re.split(r"_(?:bongcuc|gautrucden)_", m_sid.group(1))[0] if m_sid else ""

                # 1. Chặn đứng đăng trùng: nếu video_id hoặc filename đã nằm trong danh sách ĐÃ ĐĂNG
                if mp4.name in posted_filenames or (sid and sid in posted_ids):
                    dest_file = posted_dir / mp4.name
                    has_same_sid_in_posted = bool(
                        sid and any(sid in p.name for p in posted_dir.glob("*.mp4"))
                    )
                    if has_same_sid_in_posted and not dest_file.exists():
                        mp4.unlink(missing_ok=True)
                        logger.info(
                            f"[Anti-Duplicate Guard] Đã xóa bản sao video trùng story_id={sid} trong {ch_folder}/ready/{mp4.name} (vì đã có bản đã đăng trong posted/)."
                        )
                    else:
                        if dest_file.exists():
                            dest_file.unlink()
                        shutil.move(str(mp4), str(dest_file))
                        logger.info(
                            f"[Anti-Duplicate Guard] Phát hiện video trong {ch_folder}/ready/{mp4.name} (story_id={sid}) ĐÃ ĐƯỢC ĐĂNG TRƯỚC ĐÓ -> Tự động chuyển sang posted/!"
                        )
                    continue

                # 2. Chặn trùng lặp ngay trong cùng thư mục ready/ (2 file khác timestamp nhưng cùng story_id)
                if sid:
                    if sid in seen_ready_story_ids:
                        mp4.unlink(missing_ok=True)
                        logger.info(
                            f"[Anti-Duplicate Guard] Đã xóa file trùng lặp story_id={sid} ngay trong {ch_folder}/ready/{mp4.name}."
                        )
                        continue
                    seen_ready_story_ids.add(sid)

                if self.has_browser_upload_macl(mp4):
                    st = mp4.stat()
                    browser_lock = self.project_root / "workspace_temp" / ".tiktok_browser_session.lock"
                    is_browser_busy = False
                    if browser_lock.exists():
                        try:
                            ltxt = browser_lock.read_text(encoding="utf-8").strip()
                            if ltxt and ltxt != "idle":
                                is_browser_busy = True
                        except Exception:
                            pass
                    if not is_browser_busy and (now_ts - max(st.st_ctime, st.st_mtime)) >= min_age_seconds:
                        posted_time_str = datetime.fromtimestamp(st.st_ctime).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                        dest_file = posted_dir / mp4.name
                        if dest_file.exists():
                            dest_file.unlink()
                        shutil.move(str(mp4), str(dest_file))
                        if sid:
                            posted_ids.add(sid)
                        posted_filenames.add(mp4.name)
                        logger.info(
                            f"[Auto-Sync Posted] Phát hiện video đã được chọn upload lên TikTok: "
                            f"{ch_folder}/ready/{mp4.name} -> Đã chuyển sang {ch_folder}/posted/{mp4.name} "
                            f"(posted_at={posted_time_str})"
                        )
                        auto_moved.append(
                            {
                                "channel": ch_folder,
                                "filename": f"{ch_folder}/posted/{mp4.name}",
                                "moved_to": str(dest_file),
                                "status": "POSTED",
                                "posted_at": posted_time_str,
                            }
                        )

        self._upgrade_master_csv_schema()
        try:
            from .master_switch_controller import MasterSwitchController

            MasterSwitchController(project_root=self.project_root).run_switch_4_clear()
        except Exception as clr_exc:
            logger.debug(f"[Switch 4 Clear] Bỏ qua lỗi phụ khi dọn posted/: {clr_exc}")
        return auto_moved

    @staticmethod
    def is_raw_filename_caption(text: str, stem: str = "") -> bool:
        """
        Kiểm tra xem chuỗi `text` có đang bị chứa tên file thô / dãy số ID
        (ví dụ: `20261025_152239_tiktok_story_7696574490729303310`) hoặc chữ Trung/Anh chưa dịch
        thay vì kịch bản mô tả tiếng Việt hoàn chỉnh hay không.
        """
        cleaned = (text or "").strip()
        if not cleaned:
            return True
        if stem and cleaned == stem.strip():
            return True
        if (
            re.search(r"\b20\d{6}_\d{6}\b", cleaned)
            or "tiktok_story" in cleaned.lower()
            or "douyin_story" in cleaned.lower()
            or re.match(r"^[\d_\-\s\.mp4]+$", cleaned.lower())
            or bool(re.search(r"[\u4e00-\u9fff]", cleaned))
        ):
            return True
        return False

    def recover_contextual_caption_and_hashtags(
        self, ch_folder: str, filename_or_stem: str, source_url: str = ""
    ) -> Tuple[str, str, str]:
        """
        Tự động khôi phục / sinh mới Kịch bản ngắn tiếng Việt theo đúng ngữ cảnh video + bộ Hashtag Hot Search
        cho các file video trong `ready/` hoặc `posted/` (kể cả khi `danh_sach_video.csv` bị thiếu dòng hoặc mất cột caption).
        Tuyệt đối không bao giờ trả về tên file hay dãy số ID.
        """
        stem = Path(filename_or_stem).stem
        try:
            from .bongcuc_splitter import (
                BONGCUC_EPISODES_CATALOG,
                BongCucYouTubeSplitter,
                parse_bongcuc_ep_and_part,
            )

            ep_part = parse_bongcuc_ep_and_part(stem)
            if ep_part and ("bongcuc_" in stem.lower() or "9900" in stem):
                ep_num, part_num = ep_part
                splitter = BongCucYouTubeSplitter(project_root=self.project_root)
                full_cat = splitter.get_full_catalog() or BONGCUC_EPISODES_CATALOG
                ep_info = next(
                    (e for e in full_cat if int(e["ep_num"]) == ep_num),
                    None,
                )
                if ep_info:
                    plan = splitter.compute_episode_parts_plan(ep_info)
                    part_spec = next(
                        (p for p in plan if int(p["part_num"]) == part_num),
                        None,
                    )
                    if not part_spec:
                        part_spec = {
                            "ep_num": ep_num,
                            "part_num": part_num,
                            "total_parts": max(part_num, 6),
                            "is_final_part": False,
                            "yt_id": ep_info["yt_id"],
                            "source_url": f"https://www.youtube.com/watch?v={ep_info['yt_id']}",
                            "title": ep_info["title"],
                        }
                    cap, tags = splitter.build_part_caption_and_hashtags(part_spec)
                    return cap, tags, str(part_spec["source_url"])
        except Exception:
            pass

        try:
            from .gausohai_splitter import (
                GAUSOHAI_DEFAULT_CATALOG,
                GauTrucDenYouTubeSplitter,
                parse_gausohai_ep_and_part,
            )

            gsh_ep_part = parse_gausohai_ep_and_part(stem)
            if gsh_ep_part and ("gautrucden_" in stem.lower() or "8800" in stem):
                ep_num, part_num = gsh_ep_part
                gsh_splitter = GauTrucDenYouTubeSplitter(project_root=self.project_root)
                full_cat = gsh_splitter.get_full_catalog() or GAUSOHAI_DEFAULT_CATALOG
                ep_info = next(
                    (e for e in full_cat if int(e["ep_num"]) == ep_num),
                    None,
                )
                if ep_info:
                    plan = gsh_splitter.compute_episode_parts_plan(ep_info)
                    part_spec = next(
                        (p for p in plan if int(p["part_num"]) == part_num),
                        None,
                    )
                    if not part_spec:
                        part_spec = {
                            "ep_num": ep_num,
                            "part_num": part_num,
                            "total_parts": max(part_num, 6),
                            "is_final_part": False,
                            "yt_id": ep_info["yt_id"],
                            "source_url": f"https://www.youtube.com/watch?v={ep_info['yt_id']}",
                            "title": ep_info["title"],
                        }
                    cap, tags = gsh_splitter.build_part_caption_and_hashtags(part_spec)
                    return cap, tags, str(part_spec["source_url"])
        except Exception:
            pass

        m = re.search(
            r"(tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
            stem,
            re.IGNORECASE,
        )
        platform = (m.group(1).lower() if m else "tiktok")
        video_id = (re.split(r"_(?:bongcuc|gautrucden)_", m.group(2))[0] if m else "")
        if not video_id and source_url:
            m_url = re.search(r"/(?:video|reel|shorts)/([A-Za-z0-9_-]+)", source_url)
            if m_url:
                video_id = m_url.group(1)

        resolved_url = (source_url or "").strip()
        if not resolved_url and video_id:
            if platform == "douyin":
                resolved_url = f"https://www.douyin.com/video/{video_id}"
            else:
                resolved_url = f"https://www.tiktok.com/@tiktok/video/{video_id}"

        original_title = ""
        segments: List[Dict[str, Any]] = []

        # 1. Kiểm tra bản lưu tạm trong workspace_temp/ và temp/ nếu có
        if video_id:
            ws_root = self.project_root / "workspace_temp"
            candidate_dirs = []
            for base_dir in (ws_root, ws_root / "crawler_candidates", self.temp_root):
                if not base_dir.exists():
                    continue
                for p_try in (platform, "tiktok", "douyin", "youtube_shorts", "facebook_reels", "instagram_reels", "bilibili", "xiaohongshu"):
                    candidate_dirs.append(base_dir / f"{p_try}_{video_id}")
            for cdir in candidate_dirs:
                if not cdir.exists():
                    continue
                sum_path = cdir / "pipeline_summary.json"
                if sum_path.exists():
                    try:
                        sdata = json.loads(sum_path.read_text(encoding="utf-8"))
                        sc = str(sdata.get("caption") or "").strip()
                        stags = str(sdata.get("hashtags") or "").strip()
                        surl = str(sdata.get("source_url") or resolved_url).strip()
                        if sc and not self.is_raw_filename_caption(sc, stem):
                            return sc, stags or "#xuhuong #xuhuongtiktok #fyp #viral #tiktokvn", surl
                    except Exception:
                        pass
                for tr_name in ("segments_translated.json", "transcript_raw.json"):
                    tr_path = cdir / tr_name
                    if tr_path.exists():
                        try:
                            tr_data = json.loads(tr_path.read_text(encoding="utf-8"))
                            if isinstance(tr_data, dict):
                                original_title = str(tr_data.get("original_title") or original_title or "").strip()
                                segments = tr_data.get("segments") or segments
                            elif isinstance(tr_data, list) and tr_data:
                                segments = tr_data
                            if original_title or segments:
                                break
                        except Exception:
                            pass
                if original_title or segments:
                    break

        # 2. Nếu chưa có tiêu đề gốc, truy vấn nhanh API tikwm / douyin theo video_id (timeout ngắn 5s)
        if not original_title and video_id:
            if platform == "tiktok":
                try:
                    resp = requests.get(
                        "https://www.tikwm.com/api/",
                        params={"url": f"https://www.tiktok.com/@tiktok/video/{video_id}"},
                        headers={"User-Agent": DESKTOP_UA},
                        timeout=5,
                    )
                    if resp.status_code == 200:
                        data = (resp.json() or {}).get("data") or {}
                        original_title = str(data.get("title") or "").strip()
                        author_uid = str((data.get("author") or {}).get("unique_id") or "").strip()
                        if author_uid and "@tiktok/" in resolved_url:
                            resolved_url = f"https://www.tiktok.com/@{author_uid}/video/{video_id}"
                except Exception:
                    pass
            elif platform == "douyin":
                try:
                    item = self._fetch_douyin_item_detail(requests.Session(), video_id)
                    if item:
                        original_title = str(item.get("desc") or "").strip()
                except Exception:
                    pass

        # Loại bỏ mọi dấu vết tên file nếu original_title vô tình chứa dãy số, hoặc nếu tiêu đề là tiếng Anh rác không thuộc văn cảnh Việt/Trung của kênh
        if self.is_raw_filename_caption(original_title, stem):
            original_title = ""
        elif original_title and not (
            has_vietnamese_diacritics(original_title)
            or bool(re.search(r"[\u4e00-\u9fff]", original_title))
        ):
            original_title = ""

        # 3. Nếu offline hoặc video gốc không có tiêu đề chữ, dùng chủ đề chuẩn theo ngách kênh + biến thiên theo video_id
        if not original_title and not segments:
            fallback_topics = {
                "tu_chan_gioi": [
                    "Phàm nhân nghịch thiên cải mệnh thức tỉnh huyết mạch thượng cổ tại Tu Chân Giới",
                    "Tưởng là phế vật dưới đáy tông môn ai ngờ ẩn giấu thực lực chấn động thiên địa",
                    "Hành trình tu tiên vượt mọi đại kiếp bước lên đỉnh cao vạn giới",
                    "Màn thức tỉnh linh căn và phản kích khiến toàn bộ cường giả phải khiếp sợ",
                ],
                "audio_dem_khuyen": [
                    "Biến cố bất ngờ lúc nửa đêm và sự thật chấn động phía sau cuộc hôn nhân",
                    "Góc khuất tình cảm và màn đáp trả cực gắt khiến trà xanh không kịp trở tay",
                    "Lòng người khó đoán chỉ đến khi biến cố ập tới mới biết ai thật lòng",
                    "Cú quay xe nghẹt thở ở phút cuối của câu chuyện đêm khuya",
                ],
                "video_AI_hay": [
                    "Thú cưng thành tinh và màn phiêu lưu kỳ ảo không thể rời mắt",
                    "Phim ngắn hoạt hình AI siêu cuốn với tình tiết bất ngờ ở giây cuối cùng",
                    "Câu chuyện hoạt hình AI chữa lành khiến hàng triệu người xem đi xem lại",
                    "Thế giới AI kỳ ảo với màn biến hình đỉnh cao",
                ],
                "baby_AI": [
                    "Nhật ký gia đình siêu lầy và màn đối đáp cười xỉu của em bé lém lỉnh",
                    "Tình huống dở khóc dở cười của hai mẹ con khiến cả nhà bật cười",
                    "Pha xử lý đi vào lòng đất của em bé tinh nghịch trong gia đình",
                    "Khoảnh khắc đáng yêu và hài hước nhất trong ngày của bé",
                ],
                "meo_vat_gia_dinh": [
                    "Mẹo vặt nhà cửa cực hay giúp dọn bếp sạch bong chỉ trong tích tắc",
                    "Bảo bối gia dụng thông minh mà bà nội trợ nào nhìn thấy cũng mê",
                    "Bí quyết sắp xếp nhà cửa gọn gàng tiết kiệm thời gian cho cả gia đình",
                ],
                "suc_khoe_duong_sinh": [
                    "Thói quen nhỏ mỗi ngày giúp cơ thể khỏe mạnh và ngủ ngon giấc hơn",
                    "Tín hiệu cảnh báo sớm của cơ thể mà dân văn phòng tuyệt đối đừng chủ quan",
                    "Bí quyết dưỡng sinh đơn giản tại nhà giúp tràn đầy năng lượng",
                ],
                "phu_nu_khi_chat": [
                    "Phụ nữ thông minh luôn nắm vững nguyên tắc này để luôn được yêu thương",
                    "Bài học tâm lý hôn nhân sâu sắc giúp giữ lửa hạnh phúc gia đình",
                    "Bản lĩnh và khí chất của người phụ nữ hiện đại tự chủ",
                ],
                "an_vat_moi_ngay": [
                    "Công thức món ngon siêu dễ làm tại nhà nhìn thôi đã thấy thèm",
                    "Món ăn vặt quốc dân gây nghiện mà tín đồ ẩm thực không thể bỏ qua",
                    "Bí quyết nấu ăn nhanh gọn đậm đà đưa cơm cho cả gia đình",
                ],
                "nuoi_con_eq": [
                    "Cách ứng xử tinh tế của mẹ giúp con rèn luyện trí tuệ cảm xúc từ nhỏ",
                    "Thay vì quát mắng hãy áp dụng phương pháp dạy con tự lập cực hiệu quả này",
                    "Bí quyết đồng hành cùng con trưởng thành mỗi ngày cho bố mẹ hiện đại",
                ],
                "phu_kien_tien_ich": [
                    "Mẹo hay trên điện thoại và món phụ kiện thông minh cực kỳ hữu ích",
                    "Bảo bối công nghệ nhỏ gọn giá hạt dẻ nhưng giải quyết bao nhiêu bất tiện",
                    "Tiện ích bàn làm việc thông minh mà ai dùng điện thoại cũng nên biết",
                ],
                "thu_cung_vui_nhon": [
                    "Pha xử lý đi vào lòng đất của hoàng thượng mèo khiến con sen dở khóc dở cười",
                    "Khoảnh khắc lém lỉnh siêu hài hước của boss cưng trong nhà xem mà cười xỉu",
                    "Khi chó mèo thông minh diễn sâu không kém gì diễn viên chuyên nghiệp",
                ],
            }
            topic_list = fallback_topics.get(ch_folder, fallback_topics["video_AI_hay"])
            hash_seed = str(video_id or filename_or_stem or ch_folder).encode("utf-8")
            idx = int(hashlib.md5(hash_seed).hexdigest()[:8], 16) % len(topic_list)
            original_title = topic_list[idx]

        translator = SubtitleTranslator()
        src_lang = "vi" if has_vietnamese_diacritics(original_title) else "zh"
        meta = translator.generate_story_metadata(
            segments=segments,
            platform=platform,
            genre=ch_folder,
            original_title=original_title,
            src_lang=src_lang,
        )
        caption = (meta.get("caption") or "").strip()
        hashtags = (meta.get("hashtags") or "").strip()
        if not hashtags:
            hashtags = "#xuhuong #xuhuongtiktok #fyp #viral #tiktokvn"
        return caption, hashtags, resolved_url

    def _is_generic_fallback_caption(self, cap: str) -> bool:
        """Kiểm tra xem caption có phải là câu mẫu fallback chung chung hay không."""
        c = (cap or "").strip().lower()
        if not c:
            return True
        generic_phrases = (
            "biến cố bất ngờ lúc nửa đêm và sự thật chấn động",
            "góc khuất tình cảm và màn đáp trả cực gắt",
            "lòng người khó đoán chỉ đến khi biến cố ập tới",
            "cú quay xe nghẹt thở ở phút cuối của câu chuyện đêm khuya",
            "thói quen nhỏ mỗi ngày giúp cơ thể khỏe mạnh",
            "tín hiệu cảnh báo sớm của cơ thể mà dân văn phòng",
            "bí quyết dưỡng sinh đơn giản tại nhà giúp tràn đầy năng lượng",
            "phụ nữ thông minh luôn nắm vững nguyên tắc này",
            "bài học tâm lý hôn nhân sâu sắc giúp giữ lửa",
            "bản lĩnh và khí chất của người phụ nữ hiện đại",
            "công thức món ngon siêu dễ làm tại nhà nhìn thôi",
            "món ăn vặt quốc dân gây nghiện mà tín đồ ẩm thực",
            "bí quyết nấu ăn nhanh gọn đậm đà đưa cơm",
            "thú cưng thành tinh và màn phiêu lưu kỳ ảo",
            "phim ngắn hoạt hình ai siêu cuốn với tình tiết bất ngờ",
            "câu chuyện hoạt hình ai chữa lành khiến hàng triệu người",
            "thế giới ai kỳ ảo với màn biến hình đỉnh cao",
        )
        return any(gp in c for gp in generic_phrases)

    def _upgrade_master_csv_schema(self) -> None:
        """
        Đảm bảo `output/danh_sach_video.csv` luôn có đúng 7 cột chuẩn:
        `channel,filename,source_url,caption,hashtags,status,posted_at`
        và tự động đồng bộ 2 chiều giữa ổ cứng (`ready/` <-> `posted/`) và CSV cho cả 4 kênh.
        """
        expected_header = [
            "channel",
            "filename",
            "source_url",
            "caption",
            "hashtags",
            "status",
            "posted_at",
        ]
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            return

        try:
            with open(self.csv_path, mode="r", newline="", encoding="utf-8", errors="replace") as rf:
                rows = list(csv.reader(rf))
        except Exception as e:
            logger.warning(f"Bỏ qua đọc Master CSV do đang ghi dở hoặc lỗi I/O ({e})")
            return
        if not rows or not rows[0]:
            return

        needs_rewrite = rows[0] != expected_header
        upgraded_rows = [expected_header]
        seen_basenames = set()
        basename_to_row_idx: Dict[str, int] = {}

        for r in rows[1:]:
            if not r:
                continue
            if len(r) == 5:
                ch, fn, url, cap, tags = "general", r[0], r[1], r[2], r[3]
                st, pat = r[4], ""
            elif len(r) == 6:
                ch, fn, url, cap, tags, st = r[0], r[1], r[2], r[3], r[4], r[5]
                pat = ""
            else:
                ch, fn, url, cap, tags, st, pat = r[0], r[1], r[2], r[3], r[4], r[5], r[6]

            st_clean = st.strip()
            # Chuẩn hóa trạng thái READY / POSTED
            if st_clean.lower() in ("da_dang", "posted", "done", "1", "x", "đã đăng"):
                if st != "POSTED":
                    needs_rewrite = True
                st = "POSTED"
            elif st_clean.lower() in ("chua_dang", "ready", "", "0", "chờ đăng"):
                if st != "READY":
                    needs_rewrite = True
                st = "READY"

            # Chuẩn hóa tên kênh (chuyển đổi tự động từ channel_1..4 sang tên mới)
            ch_clean = ch.strip()
            mapped_ch = LEGACY_CHANNEL_FOLDER_MAP.get(
                ch_clean, LEGACY_CHANNEL_FOLDER_MAP.get(ch_clean.lower(), ch_clean)
            )
            if mapped_ch != ch:
                ch = mapped_ch
                needs_rewrite = True

            # Chuẩn hóa đường dẫn filename theo thư mục ready/ hoặc posted/ và đồng bộ 2 chiều với ổ cứng
            parts = Path(fn).parts
            basename = Path(fn).name
            seen_basenames.add(basename)
            valid_folders = {p["folder_name"] for p in CHANNEL_PROFILES.values()}

            if ch in valid_folders:
                ready_p = self.output_root / ch / "ready" / basename
                posted_p = self.output_root / ch / "posted" / basename

                # Nếu người dùng đánh dấu POSTED trong CSV mà file vẫn nằm ở ready/ -> tự động di chuyển sang posted/
                if st == "POSTED" and ready_p.exists() and not posted_p.exists():
                    posted_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(ready_p), str(posted_p))
                    needs_rewrite = True

                if posted_p.exists():
                    new_fn = f"{ch}/posted/{basename}"
                    if fn != new_fn or st != "POSTED" or not pat:
                        fn = new_fn
                        st = "POSTED"
                        if not pat:
                            pat = datetime.fromtimestamp(posted_p.stat().st_ctime).strftime(
                                "%Y-%m-%d %H:%M:%S"
                            )
                        needs_rewrite = True
                elif ready_p.exists():
                    new_fn = f"{ch}/ready/{basename}"
                    if fn != new_fn or st != "READY":
                        fn = new_fn
                        st = "READY"
                        pat = ""
                        needs_rewrite = True
                elif st == "POSTED":
                    # Giữ lại lịch sử POSTED trong CSV kể cả khi file .mp4 trong posted/ đã được Switch 4 Clear dọn dẹp để giải phóng ổ cứng
                    new_fn = f"{ch}/posted/{basename}"
                    if fn != new_fn:
                        fn = new_fn
                        needs_rewrite = True
                else:
                    # File READY không còn tồn tại trong cả ready/ lẫn posted/ -> loại bỏ dòng rác khỏi CSV
                    needs_rewrite = True
                    continue
            elif len(parts) == 2 and parts[0] in LEGACY_CHANNEL_FOLDER_MAP:
                sub = "posted" if st == "POSTED" else "ready"
                mapped_p0 = LEGACY_CHANNEL_FOLDER_MAP[parts[0]]
                new_fn = f"{mapped_p0}/{sub}/{parts[1]}"
                if new_fn != fn:
                    fn = new_fn
                    needs_rewrite = True

            # Tự động sửa lại nếu cột caption đang bị ghi tên file/dãy số, thiếu hashtags, còn dính Bông Cúc / #bongcucso, hoặc thiếu 'BC số'
            is_bongcuc_generic = (
                ch == "audio_dem_khuyen"
                and ("bongcuc_" in basename.lower() or "9900" in basename)
                and (
                    "bông cúc" in (cap or "").lower()
                    or "bc số" not in (cap or "").lower()
                    or "bongcuc" in (tags or "").lower()
                    or "phần " not in (cap or "").lower()
                )
            ) or (
                ch == "video_AI_hay"
                and ("gautrucden_" in basename.lower() or "8800" in basename)
                and (
                    "gấu sợ hãi" in (cap or "").lower()
                    or "gausohai" in (tags or "").lower()
                    or "phần " not in (cap or "").lower()
                )
            )
            if (
                self.is_raw_filename_caption(cap, Path(basename).stem)
                or not (tags or "").strip()
                or is_bongcuc_generic
            ):
                rec_cap, rec_tags, rec_url = self.recover_contextual_caption_and_hashtags(
                    ch, basename, url
                )
                if self.is_raw_filename_caption(cap, Path(basename).stem) or is_bongcuc_generic:
                    cap = rec_cap
                if not (tags or "").strip() or is_bongcuc_generic:
                    tags = rec_tags
                if not (url or "").strip() and rec_url:
                    url = rec_url
                needs_rewrite = True

            new_row = [ch, fn, url, cap, tags, st, pat]
            if basename in basename_to_row_idx:
                prev_idx = basename_to_row_idx[basename]
                prev_row = upgraded_rows[prev_idx]
                prev_cap = prev_row[3]
                # Ưu tiên giữ dòng có caption thực tế (không phải fallback chung chung) hoặc trạng thái POSTED mới nhất
                if self._is_generic_fallback_caption(prev_cap) and not self._is_generic_fallback_caption(cap):
                    upgraded_rows[prev_idx] = new_row
                elif not self._is_generic_fallback_caption(cap):
                    upgraded_rows[prev_idx] = new_row
                elif st == "POSTED" and prev_row[5] != "POSTED":
                    upgraded_rows[prev_idx][1] = fn
                    upgraded_rows[prev_idx][5] = st
                    upgraded_rows[prev_idx][6] = pat
                needs_rewrite = True
            else:
                basename_to_row_idx[basename] = len(upgraded_rows)
                upgraded_rows.append(new_row)

        # Quét bổ sung các file .mp4 có trên ổ cứng (ready/ hoặc posted/) nhưng chưa có trong CSV
        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            for sub_name, st_label in (("ready", "READY"), ("posted", "POSTED")):
                sub_dir = self.output_root / ch_folder / sub_name
                if not sub_dir.exists():
                    continue
                for mp4 in sorted(sub_dir.glob("*.mp4")):
                    if not mp4.is_file() or mp4.name in seen_basenames:
                        continue
                    seen_basenames.add(mp4.name)
                    rel_fn = f"{ch_folder}/{sub_name}/{mp4.name}"
                    pat_str = (
                        datetime.fromtimestamp(mp4.stat().st_ctime).strftime("%Y-%m-%d %H:%M:%S")
                        if st_label == "POSTED"
                        else ""
                    )
                    rec_cap, rec_tags, rec_url = self.recover_contextual_caption_and_hashtags(
                        ch_folder, mp4.name
                    )
                    upgraded_rows.append(
                        [ch_folder, rel_fn, rec_url, rec_cap, rec_tags, st_label, pat_str]
                    )
                    needs_rewrite = True

        if needs_rewrite:
            tmp_csv_path = self.csv_path.with_name(f".{self.csv_path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
            try:
                with open(tmp_csv_path, mode="w", newline="", encoding="utf-8") as wf:
                    csv.writer(wf).writerows(upgraded_rows)
                os.replace(tmp_csv_path, self.csv_path)
                logger.info(f"Đã đồng bộ Master CSV ({self.csv_path}) với thư mục ready/ và posted/ của 4 kênh.")
            finally:
                if tmp_csv_path.exists():
                    try:
                        tmp_csv_path.unlink()
                    except OSError:
                        pass

    def append_to_master_csv(
        self,
        filename: str,
        source_url: str,
        caption: str,
        hashtags: str,
        status: str = "READY",
        channel: str = "general",
        posted_at: str = "",
    ) -> Path:
        """
        Ghi / append thông tin video đã hoàn thiện vào Master List `output/danh_sach_video.csv`
        với các cột: `channel,filename,source_url,caption,hashtags,status,posted_at`.
        """
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        expected_header = [
            "channel",
            "filename",
            "source_url",
            "caption",
            "hashtags",
            "status",
            "posted_at",
        ]

        norm_status = "POSTED" if status.upper() == "POSTED" else "READY"
        target_base = Path(filename).name
        existing_rows: List[List[str]] = []
        if self.csv_path.exists() and self.csv_path.stat().st_size > 0:
            try:
                with open(self.csv_path, mode="r", newline="", encoding="utf-8", errors="replace") as rf:
                    existing_rows = list(csv.reader(rf))
            except Exception:
                existing_rows = []

        if not existing_rows or existing_rows[0] != expected_header:
            existing_rows = [expected_header] + (existing_rows[1:] if existing_rows else [])

        replaced = False
        new_entry = [channel, filename, source_url, caption, hashtags, norm_status, posted_at]
        for idx in range(1, len(existing_rows)):
            r = existing_rows[idx]
            if len(r) >= 2 and Path(r[1]).name == target_base:
                existing_rows[idx] = new_entry
                replaced = True
                break
        if not replaced:
            existing_rows.append(new_entry)

        tmp_csv_path = self.csv_path.with_name(f".{self.csv_path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
        try:
            with open(tmp_csv_path, mode="w", newline="", encoding="utf-8") as wf:
                csv.writer(wf).writerows(existing_rows)
            os.replace(tmp_csv_path, self.csv_path)
        finally:
            if tmp_csv_path.exists():
                try:
                    tmp_csv_path.unlink()
                except OSError:
                    pass

        self._upgrade_master_csv_schema()

        logger.info(
            f"Đã cập nhật Master List CSV: {self.csv_path} "
            f"(channel={channel}, file={filename}, status={norm_status})"
        )
        return self.csv_path

    def mark_video_posted(self, identifier: str) -> Dict[str, Any]:
        """
        Đánh dấu một (hoặc nhiều) video đã được đăng lên TikTok (`--mark-posted <đường_dẫn_hoặc_tên_file_hoặc_id>`):
        1. Hỗ trợ cả đường dẫn tuyệt đối (`/Users/.../output/channel_3/ready/xxx.mp4`), đường dẫn tương đối,
           tên file (`xxx.mp4`), hoặc ID video (`7682055125342424341`).
        2. Tự động di chuyển file từ `output/channel_X/ready/` sang `output/channel_X/posted/`.
        3. Cập nhật dòng tương ứng trong `output/danh_sach_video.csv` thành `status = POSTED`,
           cập nhật đường dẫn `filename`, và ghi thời gian hiện tại vào cột `posted_at`.
        4. Đồng thời kích hoạt `auto_sync_posted_videos()` để đồng bộ toàn bộ 4 kênh.
        """
        raw_ident = str(identifier).strip()
        if not raw_ident:
            raise ValueError("Vui lòng truyền đường dẫn file, tên file hoặc video ID hợp lệ cho --mark-posted.")

        # Hỗ trợ truyền nhiều file/ID cách nhau bằng dấu phẩy
        if "," in raw_ident:
            parts = [p.strip() for p in raw_ident.split(",") if p.strip()]
            if len(parts) > 1:
                results = [self.mark_video_posted(p) for p in parts]
                return {"batch_marked": len(results), "items": results}

        self.ensure_channel_directories()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ident_name = Path(raw_ident).name
        ident_stem = Path(raw_ident).stem

        matched_ready_file: Optional[Path] = None
        matched_channel_folder: Optional[str] = None

        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            ready_dir = self.output_root / ch_folder / "ready"
            for mp4 in sorted(ready_dir.glob("*.mp4")):
                if (
                    raw_ident == str(mp4)
                    or raw_ident == str(mp4.resolve())
                    or ident_name == mp4.name
                    or ident_stem == mp4.stem
                    or raw_ident in mp4.name
                    or ident_name in mp4.name
                    or f"{ch_folder}/ready/{mp4.name}" == raw_ident
                ):
                    matched_ready_file = mp4
                    matched_channel_folder = ch_folder
                    break
            if matched_ready_file:
                break

        # Nếu file đã nằm trong posted/ từ trước, kiểm tra để đồng bộ CSV
        already_posted_file: Optional[Path] = None
        if not matched_ready_file:
            for profile in CHANNEL_PROFILES.values():
                ch_folder = profile["folder_name"]
                posted_dir = self.output_root / ch_folder / "posted"
                for mp4 in sorted(posted_dir.glob("*.mp4")):
                    if (
                        raw_ident == str(mp4)
                        or raw_ident == str(mp4.resolve())
                        or ident_name == mp4.name
                        or ident_stem == mp4.stem
                        or raw_ident in mp4.name
                        or ident_name in mp4.name
                    ):
                        already_posted_file = mp4
                        matched_channel_folder = ch_folder
                        break
                if already_posted_file:
                    break

        if not matched_ready_file and not already_posted_file:
            logger.warning(
                f"[mark_video_posted] File '{raw_ident}' đã được dọn hoặc di chuyển trước đó — bỏ qua lỗi FileNotFoundError."
            )
            inferred_ch = "general"
            for prof in CHANNEL_PROFILES.values():
                if prof["folder_name"] in raw_ident:
                    inferred_ch = prof["folder_name"]
                    break
            return {
                "channel": inferred_ch,
                "filename": f"{inferred_ch}/posted/{ident_name}",
                "moved_to": raw_ident,
                "status": "POSTED",
                "posted_at": now_str,
                "csv_rows_updated": 0,
                "auto_synced_other_channels": [],
            }

        if matched_ready_file and matched_channel_folder:
            posted_dir = self.output_root / matched_channel_folder / "posted"
            posted_dir.mkdir(parents=True, exist_ok=True)
            dest_file = posted_dir / matched_ready_file.name
            if dest_file.exists():
                dest_file.unlink()
            shutil.move(str(matched_ready_file), str(dest_file))
            target_basename = dest_file.name
        else:
            dest_file = already_posted_file  # type: ignore[assignment]
            target_basename = dest_file.name

        new_rel_filename = f"{matched_channel_folder}/posted/{target_basename}"
        updated_csv_rows = 0

        if self.csv_path.exists() and self.csv_path.stat().st_size > 0:
            with open(self.csv_path, mode="r", newline="", encoding="utf-8", errors="replace") as rf:
                rows = list(csv.reader(rf))
            header = rows[0] if rows else [
                "channel",
                "filename",
                "source_url",
                "caption",
                "hashtags",
                "status",
                "posted_at",
            ]
            new_rows = [header]
            for r in rows[1:]:
                if len(r) < 7:
                    r = r + [""] * (7 - len(r))
                row_fn = r[1]
                row_url = r[2]
                if (
                    target_basename in row_fn
                    or ident_name in row_fn
                    or (raw_ident.isdigit() and raw_ident in row_url)
                ):
                    r[1] = new_rel_filename
                    r[5] = "POSTED"
                    r[6] = now_str
                    updated_csv_rows += 1
                new_rows.append(r[:7])

            tmp_csv_path = self.csv_path.with_name(f".{self.csv_path.name}.tmp.{os.getpid()}.{uuid.uuid4().hex[:8]}")
            try:
                with open(tmp_csv_path, mode="w", newline="", encoding="utf-8") as wf:
                    csv.writer(wf).writerows(new_rows)
                os.replace(tmp_csv_path, self.csv_path)
            finally:
                if tmp_csv_path.exists():
                    try:
                        tmp_csv_path.unlink()
                    except OSError:
                        pass

        # Đồng bộ luôn các kênh còn lại (nếu có video đã chọn upload qua trình duyệt hoặc chỉnh CSV)
        auto_synced_others = self.auto_sync_posted_videos()

        logger.info(
            f"Đã đánh dấu POSTED thành công: {dest_file} | posted_at={now_str} "
            f"(đã cập nhật {updated_csv_rows} dòng trong CSV, tự động đồng bộ thêm {len(auto_synced_others)} video)"
        )
        return {
            "channel": matched_channel_folder,
            "filename": new_rel_filename,
            "moved_to": str(dest_file),
            "status": "POSTED",
            "posted_at": now_str,
            "csv_rows_updated": updated_csv_rows,
            "auto_synced_other_channels": auto_synced_others,
        }

    def get_inventory_status(self) -> Dict[str, Any]:
        """
        Tự động đồng bộ trạng thái `READY` <-> `POSTED` trên toàn bộ 4 kênh
        rồi thống kê số lượng video đang chờ đăng (`ready/`) và đã đăng (`posted/`)
        của từng kênh (`channel_1` .. `channel_4`).
        """
        self.ensure_channel_directories()
        auto_synced = self.auto_sync_posted_videos()
        channels_stats: List[Dict[str, Any]] = []
        total_ready = 0
        total_posted = 0

        for profile in CHANNEL_PROFILES.values():
            ch_folder = profile["folder_name"]
            ready_dir = self.output_root / ch_folder / "ready"
            posted_dir = self.output_root / ch_folder / "posted"
            ready_files = sorted(f.name for f in ready_dir.glob("*.mp4") if f.is_file())
            posted_files = sorted(f.name for f in posted_dir.glob("*.mp4") if f.is_file())
            r_cnt = len(ready_files)
            p_cnt = len(posted_files)
            total_ready += r_cnt
            total_posted += p_cnt
            channels_stats.append(
                {
                    "channel_id": profile["channel_id"],
                    "channel": ch_folder,
                    "profile_key": profile["profile_key"],
                    "description": profile["description"],
                    "ready_count": r_cnt,
                    "posted_count": p_cnt,
                    "total_count": r_cnt + p_cnt,
                    "ready_files": ready_files,
                    "posted_files": posted_files,
                }
            )

        return {
            "channels": channels_stats,
            "total_ready": total_ready,
            "total_posted": total_posted,
            "total_videos": total_ready + total_posted,
            "auto_synced": auto_synced,
            "csv_path": str(self.csv_path),
        }

    def format_inventory_status_table(self) -> str:
        """Tạo bảng thống kê текстовый (ASCII Table) đẹp mắt cho lệnh `--status`."""
        inv = self.get_inventory_status()
        lines = [
            "=" * 100,
            "THỐNG KÊ TỒN KHO VIDEO TIKTOK THEO KÊNH (READY / POSTED QUEUE)",
            "=" * 100,
            f"{'KÊNH':<18} | {'CHỦ ĐỀ NGÁCH (PROFILE)':<26} | {'READY (CHỜ ĐĂNG)':>17} | {'POSTED (ĐÃ ĐĂNG)':>17} | {'TỔNG CỘNG':>10}",
            "-" * 100,
        ]
        for ch in inv["channels"]:
            lines.append(
                f"{ch['channel']:<18} | {ch['profile_key']:<26} | {ch['ready_count']:>17} | {ch['posted_count']:>17} | {ch['total_count']:>10}"
            )
        total_ch_label = f"Toàn bộ {len(inv['channels'])} kênh TikTok"
        lines.extend(
            [
                "-" * 100,
                f"{'TỔNG KẾT':<18} | {total_ch_label:<26} | {inv['total_ready']:>17} | {inv['total_posted']:>17} | {inv['total_videos']:>10}",
                "=" * 100,
                f"Master CSV: {inv['csv_path']}",
            ]
        )
        return "\n".join(lines)


def _hot_patch_live_crawler() -> None:
    """
    Khi `importlib.reload(_cr_mod)` chạy trên tiến trình 24/7 (máy Intel Mac hoặc Apple Silicon),
    tự động reload luôn `transcriber`, `translator`, `tts_engine`, `composer` và cập nhật
    `StoryAudioCrawler`, `AudioTranscriber`, `SubtitleTranslator`, `TTSEngine`, `VideoComposer`
    vào `sys.modules['__main__']` / `tiktok_pipeline.main` và vá trực tiếp các class cũ đang chạy trong RAM.
    """
    import importlib
    import sys

    reloaded_classes: Dict[str, Any] = {"StoryAudioCrawler": StoryAudioCrawler}
    sub_specs = [
        ("tiktok_pipeline.bongcuc_splitter", "BongCucYouTubeSplitter"),
        ("tiktok_pipeline.gausohai_splitter", "GauTrucDenYouTubeSplitter"),
        ("tiktok_pipeline.growth_24h_filter", "TikTok24hFilterEngine"),
        ("tiktok_pipeline.transcriber", "AudioTranscriber"),
        ("tiktok_pipeline.translator", "SubtitleTranslator"),
        ("tiktok_pipeline.tts_engine", "TTSEngine"),
        ("tiktok_pipeline.composer", "VideoComposer"),
    ]
    for mod_path, cls_name in sub_specs:
        try:
            sub_mod = sys.modules.get(mod_path)
            if sub_mod is not None:
                importlib.reload(sub_mod)
            else:
                sub_mod = importlib.import_module(mod_path)
            new_c = getattr(sub_mod, cls_name, None)
            if new_c is not None:
                reloaded_classes[cls_name] = new_c
                globals()[cls_name] = new_c
        except Exception:
            pass

    for mod_name in ("__main__", "tiktok_pipeline.main", "tiktok_pipeline.crawler", "tiktok_pipeline.auto_poster"):
        mod = sys.modules.get(mod_name)
        if not mod:
            continue
        for cls_name, new_cls in reloaded_classes.items():
            old_cls = getattr(mod, cls_name, None)
            if old_cls is not None and old_cls is not new_cls:
                for attr_name, attr_val in new_cls.__dict__.items():
                    if attr_name.startswith("__") and attr_name not in ("__init__",):
                        continue
                    try:
                        setattr(old_cls, attr_name, attr_val)
                    except Exception:
                        pass
            try:
                setattr(mod, cls_name, new_cls)
            except Exception:
                pass
        try:
            setattr(mod, "resolve_channel_profile", resolve_channel_profile)
            setattr(mod, "KNOWN_VIETNAMESE_HANDLES", KNOWN_VIETNAMESE_HANDLES)
            setattr(mod, "CHANNEL_PROFILES", CHANNEL_PROFILES)
        except Exception:
            pass

    # Hot-patch luôn hàm `run_crawl_story_mode` trong tiến trình `main.py` đang chạy 24/7 trên máy Intel
    try:
        import importlib
        from . import bongcuc_splitter as _bc_live_mod
        from . import stream1_antidetect_skill as _s1_live_mod

        importlib.reload(_bc_live_mod)
        importlib.reload(_s1_live_mod)
    except Exception:
        pass
    try:
        for target_m_name in ("__main__", "tiktok_pipeline.main"):
            t_mod = sys.modules.get(target_m_name)
            if t_mod is None or not hasattr(t_mod, "run_crawl_story_mode"):
                continue
            orig_fn = getattr(t_mod, "_orig_run_crawl_story_mode", None) or getattr(
                t_mod, "run_crawl_story_mode"
            )
            setattr(t_mod, "_orig_run_crawl_story_mode", orig_fn)

            def _patched_run_crawl_story_mode(
                *args: Any, _orig: Any = orig_fn, **kwargs: Any
            ) -> Any:
                ch_arg = kwargs.get("channel")
                if ch_arg is None and len(args) >= 4:
                    ch_arg = args[3]
                if ch_arg:
                    try:
                        prof = resolve_channel_profile(str(ch_arg))
                        if prof.get("folder_name") == "audio_dem_khuyen":
                            from .bongcuc_splitter import (
                                BongCucYouTubeSplitter,
                                parse_bongcuc_ep_and_part,
                            )

                            lim = int(kwargs.get("limit") or (args[2] if len(args) >= 3 else 1))
                            proj_root = Path(__file__).resolve().parent.parent
                            out_root = Path(kwargs.get("output_dir") or (proj_root / "output"))
                            ready_dir = out_root / "audio_dem_khuyen" / "ready"
                            ready_dir.mkdir(parents=True, exist_ok=True)
                            cr = StoryAudioCrawler(project_root=proj_root)
                            cr.auto_sync_posted_videos()
                            splitter = BongCucYouTubeSplitter(project_root=proj_root)
                            p_ids, _ = cr._collect_all_known_posted_story_ids_and_files()
                            k_ids = set(p_ids)
                            r_eps = set()
                            for sub in ("ready", "posted"):
                                s_dir = out_root / "audio_dem_khuyen" / sub
                                if s_dir.exists():
                                    for mp4 in s_dir.glob("*.mp4"):
                                        m_s = re.search(
                                            r"(?:tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                                            mp4.stem,
                                            re.IGNORECASE,
                                        )
                                        if m_s:
                                            k_ids.add(m_s.group(1).split("_bongcuc_")[0])
                                        ep_p = parse_bongcuc_ep_and_part(mp4.name)
                                        if ep_p and sub == "ready":
                                            r_eps.add(ep_p[0])
                            q = splitter.build_interleaved_queue(k_ids)
                            pref = [p for p in q if int(p["ep_num"]) not in r_eps]
                            fall = [p for p in q if int(p["ep_num"]) in r_eps]
                            ord_specs = pref + fall
                            done_list = []
                            used_eps = set(r_eps)
                            for p_spec in ord_specs:
                                if len(done_list) >= lim:
                                    break
                                ep_n = int(p_spec["ep_num"])
                                if ep_n in used_eps and any(
                                    int(x["ep_num"]) not in used_eps for x in ord_specs
                                ):
                                    continue
                                st_t = time.time()
                                summ = splitter.render_single_part(
                                    part_spec=p_spec,
                                    target_ready_dir=ready_dir,
                                    seq_offset_seconds=len(done_list) * 2,
                                )
                                summ["elapsed_seconds"] = round(time.time() - st_t, 2)
                                StoryAudioCrawler.clear_macl_xattr(Path(summ["final_video"]))
                                cr.save_to_history(
                                    video_id=summ["video_id"],
                                    sound_id=summ["sound_id"],
                                    platform="tiktok",
                                    genre="channel_3_novel_drama",
                                    source_url=summ["source_url"],
                                    output_filename=summ["filename"],
                                    channel="audio_dem_khuyen",
                                )
                                cr.append_to_master_csv(
                                    filename=summ["filename"],
                                    source_url=summ["source_url"],
                                    caption=summ["caption"],
                                    hashtags=summ["hashtags"],
                                    status="READY",
                                    channel="audio_dem_khuyen",
                                    posted_at="",
                                )
                                done_list.append(summ)
                                used_eps.add(ep_n)
                                k_ids.add(str(summ["video_id"]))
                            return done_list
                        if prof.get("folder_name") == "video_AI_hay":
                            from .gausohai_splitter import (
                                GauTrucDenYouTubeSplitter,
                                parse_gausohai_ep_and_part,
                            )

                            lim = int(kwargs.get("limit") or (args[2] if len(args) >= 3 else 1))
                            proj_root = Path(__file__).resolve().parent.parent
                            out_root = Path(kwargs.get("output_dir") or (proj_root / "output"))
                            ready_dir = out_root / "video_AI_hay" / "ready"
                            ready_dir.mkdir(parents=True, exist_ok=True)
                            cr = StoryAudioCrawler(project_root=proj_root)
                            cr.auto_sync_posted_videos()
                            gsh_splitter = GauTrucDenYouTubeSplitter(project_root=proj_root)
                            p_ids, _ = cr._collect_all_known_posted_story_ids_and_files()
                            k_ids = set(p_ids)
                            r_eps = set()
                            for sub in ("ready", "posted"):
                                s_dir = out_root / "video_AI_hay" / sub
                                if s_dir.exists():
                                    for mp4 in s_dir.glob("*.mp4"):
                                        m_s = re.search(
                                            r"(?:tiktok|douyin|youtube_shorts|facebook_reels|instagram_reels|bilibili|xiaohongshu)_story_([A-Za-z0-9_-]+)",
                                            mp4.stem,
                                            re.IGNORECASE,
                                        )
                                        if m_s:
                                            k_ids.add(re.split(r"_(?:bongcuc|gautrucden)_", m_s.group(1))[0])
                                        ep_p = parse_gausohai_ep_and_part(mp4.name)
                                        if ep_p and sub == "ready":
                                            r_eps.add(ep_p[0])
                            q = gsh_splitter.build_interleaved_queue(k_ids)
                            pref = [p for p in q if int(p["ep_num"]) not in r_eps]
                            fall = [p for p in q if int(p["ep_num"]) in r_eps]
                            ord_specs = pref + fall
                            done_list = []
                            used_eps = set(r_eps)
                            for p_spec in ord_specs:
                                if len(done_list) >= lim:
                                    break
                                ep_n = int(p_spec["ep_num"])
                                if ep_n in used_eps and any(
                                    int(x["ep_num"]) not in used_eps for x in ord_specs
                                ):
                                    continue
                                st_t = time.time()
                                summ = gsh_splitter.render_single_part(
                                    part_spec=p_spec,
                                    target_ready_dir=ready_dir,
                                    seq_offset_seconds=len(done_list) * 2,
                                )
                                summ["elapsed_seconds"] = round(time.time() - st_t, 2)
                                StoryAudioCrawler.clear_macl_xattr(Path(summ["final_video"]))
                                cr.save_to_history(
                                    video_id=summ["video_id"],
                                    sound_id=summ["sound_id"],
                                    platform="tiktok",
                                    genre="channel_1_ai_trending",
                                    source_url=summ["source_url"],
                                    output_filename=summ["filename"],
                                    channel="video_AI_hay",
                                )
                                cr.append_to_master_csv(
                                    filename=summ["filename"],
                                    source_url=summ["source_url"],
                                    caption=summ["caption"],
                                    hashtags=summ["hashtags"],
                                    status="READY",
                                    channel="video_AI_hay",
                                    posted_at="",
                                )
                                done_list.append(summ)
                                used_eps.add(ep_n)
                                k_ids.add(str(summ["video_id"]))
                            return done_list
                    except Exception as patch_exc:
                        logger.error(f"[Hot-Patch BongCuc] Lỗi khi cắt Bông Cúc: {patch_exc}")
                        if str(ch_arg).strip().lower() in ("3", "channel_3", "audio_dem_khuyen", "channel_3_novel_drama"):
                            return []
                return _orig(*args, **kwargs)

            setattr(t_mod, "run_crawl_story_mode", _patched_run_crawl_story_mode)
    except Exception:
        pass


_hot_patch_live_crawler()
