# איך מריצים

דרוש Python 3.8 ומעלה, בלי התקנות. מהתיקייה הראשית של הריפו:

1. `cp your_solution/yourProjectCode/.env.example your_solution/yourProjectCode/.env`, ומדביקים בקובץ מפתח חינמי מ-Google AI Studio.
2. `python3 your_solution/yourProjectCode/travel_agent.py` מריץ את הצוות על ארבעת התרחישים. לתרחיש אחד מוסיפים `s2`.
3. `python3 instructions_and_data/selfValidationTool/validate.py` בודק את התוצרים.

| קובץ | תפקיד |
|---|---|
| `travel_agent.py` | סוכן הנסיעות: סדר, סבבים, עצירה, trace |
| `agents.py` | שלושת הסוכנים המתמחים |
| `tools.py` | סינון יעדים, חישוב עלות ובדיקת אילוצים |
| `llm.py` | הקריאה ל-Gemini |
| `prompts/` | הפרומפטים של כל הסוכנים |
| `history.py` | שומר כל הרצה ב-`run-history.md`, כולל כישלונות |
| `test_agents.py` | שלב 3: בדיקה של כל סוכן לבד |
| `single_agent.py` | שלב 1: הסוכן היחיד |
