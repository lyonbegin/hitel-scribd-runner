PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER PRIMARY KEY, description TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
INSERT OR IGNORE INTO schema_version(version,description) VALUES(1,'Source-audited research schema; v1');
CREATE TABLE region (
 region_code TEXT PRIMARY KEY CHECK(length(region_code)=10 AND region_code NOT GLOB '*[^0-9]*'),
 parent_code TEXT REFERENCES region(region_code),
 level TEXT NOT NULL CHECK(level IN ('city','district','dong')),
 name TEXT NOT NULL, map_x_raw TEXT, map_y_raw TEXT
);
CREATE INDEX idx_region_parent ON region(parent_code);
CREATE TABLE source_file (
 source_id INTEGER PRIMARY KEY, relative_path TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL CHECK(size_bytes>=0),
 source_kind TEXT NOT NULL, guest_status TEXT NOT NULL CHECK(guest_status IN ('verified','unknown','not_guest')),
 captured_at TEXT, UNIQUE(relative_path,sha256)
);
CREATE TABLE response (
 response_id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES source_file(source_id),
 record_no INTEGER NOT NULL DEFAULT 0, region_code TEXT REFERENCES region(region_code),
 category TEXT, endpoint_path TEXT, method TEXT, http_status INTEGER, captured_at TEXT,
 page_no INTEGER CHECK(page_no IS NULL OR page_no>=1), real_estate_filter TEXT, trade_filter TEXT, price_filter TEXT,
 is_more_data INTEGER CHECK(is_more_data IN (0,1)), row_count INTEGER, map_exposed_count INTEGER, non_map_exposed_included INTEGER CHECK(non_map_exposed_included IN (0,1)),
 metadata_json TEXT CHECK(metadata_json IS NULL OR json_valid(metadata_json)), UNIQUE(source_id,record_no)
);
CREATE INDEX idx_response_region_page ON response(region_code,category,page_no);
CREATE TABLE region_article_count (
 response_id INTEGER NOT NULL REFERENCES response(response_id), region_code TEXT NOT NULL REFERENCES region(region_code),
 source_count_key TEXT NOT NULL, article_count INTEGER NOT NULL CHECK(article_count>=0),
 PRIMARY KEY(response_id,region_code,source_count_key)
);
CREATE TABLE article (
 article_no TEXT PRIMARY KEY, first_seen_at TEXT, last_seen_at TEXT
);
CREATE TABLE capture_task (
 task_id TEXT PRIMARY KEY, region_code TEXT NOT NULL REFERENCES region(region_code), category TEXT NOT NULL,
 category_label TEXT, trade_filter TEXT NOT NULL DEFAULT 'all', status TEXT NOT NULL DEFAULT 'PENDING'
 CHECK(status IN ('PENDING','RUNNING','PARTIAL','COMPLETED','FAILED','BLOCKED','SKIPPED')),
 last_success_page INTEGER NOT NULL DEFAULT 0 CHECK(last_success_page>=0), terminal_observed INTEGER NOT NULL DEFAULT 0 CHECK(terminal_observed IN (0,1)),
 attempt_count INTEGER NOT NULL DEFAULT 0, updated_at TEXT, last_error TEXT,
 UNIQUE(region_code,category,trade_filter)
);
CREATE INDEX idx_task_status ON capture_task(status,region_code);
CREATE TABLE capture_attempt (
 attempt_id INTEGER PRIMARY KEY, task_id TEXT NOT NULL REFERENCES capture_task(task_id),
 started_at TEXT NOT NULL, finished_at TEXT, page_no INTEGER, result TEXT, error_code TEXT, error_message TEXT
);
CREATE TABLE schema_field_catalog (
 source_group TEXT NOT NULL, json_path TEXT NOT NULL, observed_type TEXT NOT NULL, occurrence_count INTEGER NOT NULL,
 PRIMARY KEY(source_group,json_path,observed_type)
);
CREATE TABLE listing_observation (
 observation_id INTEGER PRIMARY KEY, response_id INTEGER NOT NULL REFERENCES response(response_id),
 article_no TEXT NOT NULL REFERENCES article(article_no), row_no INTEGER NOT NULL, 
 "area1" INTEGER,
 "area2" INTEGER,
 "areaName" TEXT,
 "articleConfirmYmd" TEXT,
 "articleFeatureDesc" TEXT,
 "articleName" TEXT,
 "articleRealEstateTypeCode" TEXT,
 "articleRealEstateTypeName" TEXT,
 "articleStatus" TEXT,
 "buildingName" TEXT,
 "cpMobileArticleLinkUseAtArticleTitleYn" INTEGER,
 "cpMobileArticleLinkUseAtCpNameYn" INTEGER,
 "cpMobileArticleUrl" TEXT,
 "cpName" TEXT,
 "cpPcArticleBridgeUrl" TEXT,
 "cpPcArticleLinkUseAtArticleTitleYn" INTEGER,
 "cpPcArticleLinkUseAtCpNameYn" INTEGER,
 "cpPcArticleUrl" TEXT,
 "cpid" TEXT,
 "dealOrWarrantPrc" TEXT,
 "detailAddress" TEXT,
 "detailAddressYn" TEXT,
 "direction" TEXT,
 "floorInfo" TEXT,
 "isComplex" INTEGER,
 "isDirectTrade" INTEGER,
 "isInterest" INTEGER,
 "isLocationShow" INTEGER,
 "isPriceModification" INTEGER,
 "isSafeLessorOfHug" INTEGER,
 "isVrExposed" INTEGER,
 "latitude" TEXT,
 "longitude" TEXT,
 "priceChangeState" TEXT,
 "realEstateTypeCode" TEXT,
 "realEstateTypeName" TEXT,
 "realtorId" TEXT,
 "realtorName" TEXT,
 "rentPrc" TEXT,
 "representativeImgThumb" TEXT,
 "representativeImgTypeCode" TEXT,
 "representativeImgUrl" TEXT,
 "sameAddrCnt" INTEGER,
 "sameAddrDirectCnt" INTEGER,
 "sameAddrMaxPrc" TEXT,
 "sameAddrMinPrc" TEXT,
 "siteImageCount" INTEGER,
 "tradeCheckedByOwner" INTEGER,
 "tradeTypeCode" TEXT,
 "tradeTypeName" TEXT,
 "verificationTypeCode" TEXT,
 raw_row_json TEXT CHECK(raw_row_json IS NULL OR json_valid(raw_row_json)),
 UNIQUE(response_id,row_no)
);
CREATE INDEX idx_listing_article ON listing_observation(article_no);
CREATE INDEX idx_listing_type_trade ON listing_observation(realEstateTypeCode,tradeTypeCode);
CREATE TABLE listing_tag (
 observation_id INTEGER NOT NULL REFERENCES listing_observation(observation_id), ordinal INTEGER NOT NULL, tag TEXT NOT NULL,
 PRIMARY KEY(observation_id,ordinal)
);
CREATE TABLE detail_observation (
 detail_id INTEGER PRIMARY KEY, response_id INTEGER NOT NULL REFERENCES response(response_id), article_no TEXT NOT NULL REFERENCES article(article_no),
 rendered_text TEXT, UNIQUE(response_id,article_no)
);
CREATE INDEX idx_detail_article ON detail_observation(article_no);
CREATE TABLE detail_section (
 detail_id INTEGER NOT NULL REFERENCES detail_observation(detail_id), section_name TEXT NOT NULL, section_json TEXT NOT NULL CHECK(json_valid(section_json)),
 PRIMARY KEY(detail_id,section_name)
);
CREATE TABLE detail_detail (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "applyYN" TEXT,
 "aptConstructionCompanyName" TEXT,
 "aptHeatFuelTypeName" TEXT,
 "aptHeatMethodTypeName" TEXT,
 "aptHouseholdCount" TEXT,
 "aptName" TEXT,
 "aptParkingCount" TEXT,
 "aptParkingCountPerHousehold" TEXT,
 "aptUseApproveYmd" TEXT,
 "articleConfirmYMD" TEXT,
 "articleFeatureDescription" TEXT,
 "articleName" TEXT,
 "articleStatusCode" TEXT,
 "articleSubName" TEXT,
 "articleTypeCode" TEXT,
 "bathroomCount" TEXT,
 "buildNo" TEXT,
 "buildingName" TEXT,
 "cityName" TEXT,
 "cityNo" TEXT,
 "cortarNo" TEXT,
 "cpId" TEXT,
 "detailAddress" TEXT,
 "detailAddressYn" TEXT,
 "detailDescription" TEXT,
 "directTradeYN" TEXT,
 "divisionName" TEXT,
 "duplexYN" TEXT,
 "exposeEndYMD" TEXT,
 "exposeStartYMD" TEXT,
 "exposureAddress" TEXT,
 "floorLayerName" TEXT,
 "hasBuildingUnitInfo" INTEGER,
 "householdCountByPtp" TEXT,
 "hscpNo" TEXT,
 "isComplex" INTEGER,
 "isFalseHoodDeclared" INTEGER,
 "isInterest" INTEGER,
 "isOwnerTradeCompleted" INTEGER,
 "isSafeLessorOfHug" INTEGER,
 "isaleDealRestrictionCode" TEXT,
 "kisoConnectionYN" TEXT,
 "latitude" TEXT,
 "lawUsage" TEXT,
 "longitude" TEXT,
 "mapLocationIndicationYn" TEXT,
 "monthlyManagementCost" INTEGER,
 "moveInDiscussionPossibleYN" TEXT,
 "moveInPossibleYmd" TEXT,
 "moveInTypeCode" TEXT,
 "moveInTypeName" TEXT,
 "originBuildingName" TEXT,
 "parkingCount" INTEGER,
 "parkingPerHouseholdCount" TEXT,
 "parkingPossibleYN" TEXT,
 "principalUse" TEXT,
 "ptpName" TEXT,
 "ptpNo" TEXT,
 "realestateTypeCode" TEXT,
 "realestateTypeName" TEXT,
 "realtorId" TEXT,
 "roomCount" TEXT,
 "sectionName" TEXT,
 "totalDongCount" INTEGER,
 "tradeBuildingTypeCode" TEXT,
 "tradeCompleteYN" TEXT,
 "tradeTypeCode" TEXT,
 "tradeTypeName" TEXT,
 "verificationTypeCode" TEXT,
 "verificationTypeName" TEXT,
 "walkingTimeToNearSubway" INTEGER
);
CREATE TABLE detail_addition (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "area1" INTEGER,
 "area2" INTEGER,
 "areaName" TEXT,
 "articleConfirmYmd" TEXT,
 "articleFeatureDesc" TEXT,
 "articleName" TEXT,
 "articleRealEstateTypeCode" TEXT,
 "articleRealEstateTypeName" TEXT,
 "articleStatus" TEXT,
 "buildingName" TEXT,
 "cpMobileArticleLinkUseAtArticleTitleYn" INTEGER,
 "cpMobileArticleLinkUseAtCpNameYn" INTEGER,
 "cpMobileArticleUrl" TEXT,
 "cpName" TEXT,
 "cpPcArticleBridgeUrl" TEXT,
 "cpPcArticleLinkUseAtArticleTitleYn" INTEGER,
 "cpPcArticleLinkUseAtCpNameYn" INTEGER,
 "cpPcArticleUrl" TEXT,
 "cpid" TEXT,
 "dealOrWarrantPrc" TEXT,
 "direction" TEXT,
 "floorInfo" TEXT,
 "isComplex" INTEGER,
 "isDirectTrade" INTEGER,
 "isInterest" INTEGER,
 "isLocationShow" INTEGER,
 "isPriceModification" INTEGER,
 "isSafeLessorOfHug" INTEGER,
 "isVrExposed" INTEGER,
 "latitude" TEXT,
 "longitude" TEXT,
 "priceChangeState" TEXT,
 "realEstateTypeCode" TEXT,
 "realEstateTypeName" TEXT,
 "realtorId" TEXT,
 "realtorName" TEXT,
 "rentPrc" TEXT,
 "representativeImgThumb" TEXT,
 "representativeImgTypeCode" TEXT,
 "representativeImgUrl" TEXT,
 "sameAddrCnt" INTEGER,
 "sameAddrDirectCnt" INTEGER,
 "sameAddrMaxPrc" TEXT,
 "sameAddrMinPrc" TEXT,
 "siteImageCount" INTEGER,
 "tradeCheckedByOwner" INTEGER,
 "tradeTypeCode" TEXT,
 "tradeTypeName" TEXT,
 "verificationTypeCode" TEXT
);
CREATE TABLE detail_price (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "allRentPrice" INTEGER,
 "allWarrantPrice" INTEGER,
 "bondPrice" INTEGER,
 "dealPrice" INTEGER,
 "financePrice" INTEGER,
 "financeTypeCode" TEXT,
 "isalePrice" INTEGER,
 "middlePayment" INTEGER,
 "premiumPrice" INTEGER,
 "priceBySpace" REAL,
 "rentPrice" INTEGER,
 "rightPrice" INTEGER,
 "warrantPrice" INTEGER
);
CREATE TABLE detail_space (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "buildingSpace" REAL,
 "exclusiveRate" TEXT,
 "exclusiveSpace" REAL,
 "expectSpace" REAL,
 "groundShareSpace" REAL,
 "groundSpace" REAL,
 "supplySpace" REAL,
 "totalSpace" REAL
);
CREATE TABLE detail_floor (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "buildingHighestFloor" TEXT,
 "complexHighestFloor" TEXT,
 "correspondingFloorCount" TEXT,
 "floorInputMethodCode" TEXT,
 "floorTypeCode" TEXT,
 "totalFloorCount" TEXT,
 "undergroundFloorCount" TEXT,
 "uppergroundFloorCount" TEXT
);
CREATE TABLE detail_facility (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "airconFacilityList" TEXT,
 "buildingCoverageRatio" TEXT,
 "directionBaseTypeCode" TEXT,
 "directionBaseTypeName" TEXT,
 "directionTypeCode" TEXT,
 "directionTypeName" TEXT,
 "entranceTypeCode" TEXT,
 "entranceTypeName" TEXT,
 "etcFacilityList" TEXT,
 "facilityPreventionWindow" TEXT,
 "facilityVeranda" TEXT,
 "floorAreaRatio" TEXT,
 "lifeFacilityList" TEXT,
 "securityFacilityList" TEXT
);
CREATE TABLE detail_oneroom (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "buildingFacilityCodes" TEXT,
 "buildingType" TEXT,
 "roofTopYN" TEXT,
 "roomFacilityCodes" TEXT,
 "roomType" TEXT
);
CREATE TABLE detail_tax (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "acquisitionTax" INTEGER,
 "brokerFee" REAL,
 "digitalRevenuStamp" REAL,
 "eduTax" INTEGER,
 "maxBrokerFee" REAL,
 "nationHouseBond" REAL,
 "registApplyFee" INTEGER,
 "registFee" REAL,
 "registTax" REAL,
 "specialTax" INTEGER,
 "totalPrice" INTEGER
);
CREATE TABLE detail_land_price (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "bildNo" TEXT,
 "dongNm" TEXT,
 "existHo" TEXT,
 "hoFloor" TEXT,
 "hscpNm" TEXT,
 "hscpNo" TEXT,
 "hscpType" TEXT,
 "pilotiYn" TEXT,
 "prevPrice" TEXT,
 "price" TEXT,
 "ptpNo" TEXT,
 "stdYear" INTEGER,
 "stdYmd" INTEGER,
 "supplyArea" TEXT,
 "totalArea" TEXT
);
CREATE TABLE detail_administration_cost_info (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "chargeCodeType" TEXT,
 "chargeCriteriaCode" TEXT
);
CREATE TABLE detail_realtor (
 detail_id INTEGER PRIMARY KEY REFERENCES detail_observation(detail_id),
 "address" TEXT,
 "badgeType" TEXT,
 "cellPhoneNo" TEXT,
 "cortarNo" TEXT,
 "dealCount" INTEGER,
 "establishRegistrationNo" TEXT,
 "exposeTelTypeCode" TEXT,
 "homePageUrl" TEXT,
 "interlockId" TEXT,
 "isCellPhoneExposure" INTEGER,
 "isRepresentativeTelExposure" INTEGER,
 "latitude" REAL,
 "leaseCount" INTEGER,
 "longitude" REAL,
 "ownerArticleCount" INTEGER,
 "profileFullImageUrl" TEXT,
 "profileImageUrl" TEXT,
 "realtorId" TEXT,
 "realtorName" TEXT,
 "rentCount" INTEGER,
 "representativeName" TEXT,
 "representativeTelNo" TEXT,
 "shortTermRentCount" INTEGER,
 "tradeCompleteCount" INTEGER
);
CREATE TABLE detail_array_item (
 detail_id INTEGER NOT NULL REFERENCES detail_observation(detail_id), json_path TEXT NOT NULL, ordinal INTEGER NOT NULL,
 item_json TEXT NOT NULL CHECK(json_valid(item_json)), PRIMARY KEY(detail_id,json_path,ordinal)
);
CREATE TABLE classification_result (
 classification_id INTEGER PRIMARY KEY, article_no TEXT NOT NULL REFERENCES article(article_no), detail_id INTEGER REFERENCES detail_observation(detail_id),
 taxonomy_version TEXT NOT NULL, label TEXT NOT NULL, value_json TEXT NOT NULL CHECK(json_valid(value_json)), confidence REAL CHECK(confidence BETWEEN 0 AND 1),
 evidence_json TEXT CHECK(evidence_json IS NULL OR json_valid(evidence_json)), model_version TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_classification_article ON classification_result(article_no,label);
CREATE VIEW latest_listing AS
 SELECT o.*,r.region_code,r.category,r.captured_at FROM listing_observation o JOIN response r USING(response_id)
 WHERE o.observation_id=(SELECT o2.observation_id FROM listing_observation o2 JOIN response r2 USING(response_id)
 WHERE o2.article_no=o.article_no ORDER BY r2.captured_at DESC,o2.observation_id DESC LIMIT 1);
COMMIT;
