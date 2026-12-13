INSERT INTO salon_settings (id, name, timezone, slot_interval_minutes)
VALUES (1, 'The Style Studio', 'Asia/Kolkata', 30)
ON CONFLICT (id) DO NOTHING;

INSERT INTO services (name, category, description, duration_minutes, buffer_minutes, price)
VALUES
 ('Classic Haircut', 'Hair', 'Wash, cut and basic styling', 45, 10, 500.00),
 ('Hair Spa', 'Hair', 'Nourishing hair spa treatment', 60, 10, 1200.00),
 ('Facial', 'Skin', 'Classic cleansing and facial treatment', 60, 15, 1500.00),
 ('Manicure', 'Nails', 'Nail shaping, cuticle care and polish', 45, 5, 700.00),
 ('Head Massage', 'Wellness', 'Relaxing oil head massage', 30, 5, 400.00)
ON CONFLICT (name) DO NOTHING;

INSERT INTO stylists (name, email, phone)
VALUES
 ('Priya Sharma', 'priya@style-studio.example', '+919900000101'),
 ('Neha Verma', 'neha@style-studio.example', '+919900000102'),
 ('Rohan Mehta', 'rohan@style-studio.example', '+919900000103')
ON CONFLICT (email) DO NOTHING;

-- Priya: hair services + head massage.
INSERT INTO staff_services (stylist_id, service_id)
SELECT st.id, sv.id
FROM stylists st CROSS JOIN services sv
WHERE st.email = 'priya@style-studio.example'
  AND sv.name IN ('Classic Haircut', 'Hair Spa', 'Head Massage')
ON CONFLICT DO NOTHING;

-- Neha: skin, nails and head massage.
INSERT INTO staff_services (stylist_id, service_id)
SELECT st.id, sv.id
FROM stylists st CROSS JOIN services sv
WHERE st.email = 'neha@style-studio.example'
  AND sv.name IN ('Facial', 'Manicure', 'Head Massage')
ON CONFLICT DO NOTHING;

-- Rohan: hair and nails.
INSERT INTO staff_services (stylist_id, service_id)
SELECT st.id, sv.id
FROM stylists st CROSS JOIN services sv
WHERE st.email = 'rohan@style-studio.example'
  AND sv.name IN ('Classic Haircut', 'Hair Spa', 'Manicure')
ON CONFLICT DO NOTHING;

-- Working hours: Monday-Saturday 09:00-18:00; Sunday 10:00-16:00.
INSERT INTO staff_schedules (stylist_id, day_of_week, start_time, end_time)
SELECT st.id, d.day_of_week, d.start_time::time, d.end_time::time
FROM stylists st
CROSS JOIN (VALUES
  (1, '09:00', '18:00'), (2, '09:00', '18:00'),
  (3, '09:00', '18:00'), (4, '09:00', '18:00'),
  (5, '09:00', '18:00'), (6, '09:00', '18:00'),
  (7, '10:00', '16:00')
) AS d(day_of_week, start_time, end_time)
WHERE st.email IN (
 'priya@style-studio.example',
 'neha@style-studio.example',
 'rohan@style-studio.example'
)
ON CONFLICT DO NOTHING;
