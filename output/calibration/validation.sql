-- Independent SQL verification of the exact frozen SELECT result.
-- RESULT_SCAN is available for 24 hours; retain warehouse_check.json as evidence.
WITH src AS (SELECT * FROM TABLE(RESULT_SCAN('01c8e051-010a-375c-0013-ceb2000345de'))),
mapping AS (SELECT column1 sensor_id,column2 site_id,column3 stratum FROM VALUES (87741,'170310057','primary'),(101643,'840170310052','primary'),(164317,'170434002','primary'),(175417,'170313103','primary'),(175455,'170310022','primary'),(185079,'840180890034','primary'),(192837,'170310057','primary'),(195219,'170316005','primary'),(244039,'170310076','exploratory'),(247067,'170314007','primary'),(254189,'840170311016','primary'),(271809,'840170310052','primary'),(280642,'170316005','primary'),(287190,'171971002','primary'),(288452,'171971002','primary'),(304088,'170314201','exploratory'),(310731,'170314007','primary'),(312091,'840170890007','primary'),(314513,'170434002','primary'),(325302,'170310001','exploratory')),
paired AS (
 SELECT h.payload:SENSOR_ID::NUMBER sensor_id,m.site_id,m.stratum,
 h.payload:OBSERVED_HOUR_UTC::TIMESTAMP_NTZ hour_utc,
 IFF(hour_utc<'2026-12-05T00:00:00'::TIMESTAMP_NTZ,'train','holdout') split,
 h.payload:PM25_CF1_MEAN::DOUBLE raw,
 h.payload:PM25_CORRECTED::DOUBLE corrected,
 a.payload:CONCENTRATION_STANDARD::DOUBLE reference
 FROM src h JOIN mapping m ON h.payload:SENSOR_ID::NUMBER=m.sensor_id
 JOIN src a ON a.source='airnow_hours'
  AND a.payload:AIRNOW_SITE_ID::VARCHAR=m.site_id
  AND a.payload:OBSERVED_HOUR_UTC::TIMESTAMP_NTZ=hour_utc
 WHERE h.source='pa_hours' AND h.payload:IS_ELIGIBLE::BOOLEAN
 AND h.payload:WINDOW_CLOSED::BOOLEAN
 AND a.payload:CONCENTRATION_USABLE::BOOLEAN
 AND NOT a.payload:IS_WITHDRAWN::BOOLEAN
 AND a.payload:OBSERVATION_STATUS::VARCHAR='present'
 AND a.payload:UNIT_STANDARD::VARCHAR='ug/m3'
 AND a.payload:COUNTRY_CODE::VARCHAR='US'
 AND a.payload:IS_IN_STUDY_AREA::BOOLEAN
), grains AS (
 SELECT 'sensor_hour' grain,stratum,split,site_id,hour_utc,raw,corrected,reference
 FROM paired
 UNION ALL
 SELECT 'reference_hour',stratum,split,site_id,hour_utc,
 AVG(raw),AVG(corrected),MAX(reference) FROM paired GROUP BY 2,3,4,5
)
SELECT grain,stratum,split,COUNT(*) n,COUNT(DISTINCT site_id) sites,
 COUNT(DISTINCT hour_utc) hours,
 AVG(raw-reference) raw_bias,AVG(corrected-reference) corrected_bias,
 AVG(ABS(raw-reference)) raw_mae,AVG(ABS(corrected-reference)) corrected_mae,
 SQRT(AVG(POWER(raw-reference,2))) raw_rmse,
 SQRT(AVG(POWER(corrected-reference,2))) corrected_rmse
FROM grains GROUP BY 1,2,3 ORDER BY 1,2,3
