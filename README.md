# The Trip Quest: צוות סוכנים שמתכנן טיול קבוצתי

**מה בניתי:** צוות של 4 סוכני AI: סוכן נסיעות שמנהל, סוכן לוגיסטיקה, סוכן מסלול וסוכן ביקורת. הצוות מקבל תרחיש ומחזיר תוכנית טיול מלאה, או עוצר ושואל את נועה כשאי אפשר לעמוד בכל האילוצים. העיקרון: המודל מציע ומנמק, הקוד מחשב ופוסל.

**באיזה כלי:** Python בלי ספריות חיצוניות, ו-Gemini API במסלול החינמי (`gemini-3.5-flash-lite`, עם מעבר אוטומטי למודל גיבוי, `gemini-3.1-flash-lite` או `gemini-3.8-flash`, כשהשרת עמוס).

**איך מריצים** (Python 3.8 ומעלה):
1. `cp your_solution/yourProjectCode/.env.example your_solution/yourProjectCode/.env`, ומדביקים בקובץ מפתח מ-Google AI Studio.
2. `python3 your_solution/yourProjectCode/travel_agent.py`
3. `python3 instructions_and_data/selfValidationTool/validate.py`

**מה יצא:** הסוכן היחיד ויתר על s2 ועל s3 ("בלתי אפשרי") בכל 4 ההרצות. הצוות פתר את s1, s2 ו-s3, וב-s4 הראה למה אי אפשר והציע לנועה 3 חלופות מלאות. כל התוצרים עוברים את הבודק העצמי.

**מגבלות ידועות:** במסלול החינמי ההרצה תלויה בעומס על Gemini, ותוצאות משתנות מעט בין הרצות. פנייה לנועה אחרי 3 סבבים בלי הסכמה נבדקה בסימולציה בלבד, כי בהרצות האחרונות הצוות הגיע להסכמה בכל התרחישים.

**מאיפה להתחיל לקרוא:** [יומן הכשלים](your_solution/stage1-single-agent/failure-log.md), [תפקידי הצוות](your_solution/stage2-team-design/roles.md), [כללי העצירה והפסילה](your_solution/stage4-travel-agent/rules.md) ו[המעקב מכשל לתיקון](your_solution/stage2-team-design/failure-tracker.md).

---
הנתונים, התרחישים והבודק בתיקייה `instructions_and_data/` הם של Place IL.
