Ask @oracle to use 第一性原則、對抗性審查，以及 `geju`, `goudi`, `implement`, `code-review` skill and `.opencode/skills/*` proper skills and global proper skills to do code review and architure review over  local modifies ( Ask @oracle to read `git diff` itself) based on our coding style and focus to current task:
0. do read `./AGENTS.md` and follow ALL RULES
1. My target tech stacks: PHP 8.4 + PGSQL 14 partitioned tables +
   `../php.utils_db/trunk/` ORM. Do follow their Best Practices.
2. Make max effofts to make highend architecture clean, make max efforts
     to refactor architecture to clean. You are AI model, not human, you will
     take most hard work and dirty work to make architecture clean FIRST.
   Then think big and refactor all classes and best public API change and NO 
   new small classes ; 
   But No thin wrapper < 5 lines.
3. Do follow naming rules of `The Art of Readable code` and  using TERMs under 
   CEFR B2 under to nameing files/folders or code of variables/functions/classes 
   or writing comments / specs.  All special domain terms and well-known abbr 
   are exception.
4. Follow early check early exit to deduce indent and Following
   single-source-of-truth pattern to all.
5. No create new fallback, stickly to one spec / one format ; do REFACTOR
   to make code clean;
6. Your review is too low end ; the refactor is right direction but too low end;
  But AS a AI Coding Model, you should easy find the abstract meanings between frameworks.
  And 這是 ai model 拉的屎，亂編 field name.
  想一個 high level abstract framework
Think review/ refactor more high end ; like  workflow , like extract new public comman functions if partial likely is allowed
7. Act as senior architure enginer to review and reject found items if 
  cost/design not balance or too edge but focus on architure clean and high 
  level abstract clean
8. Act as cyber security enginer to review data flow is safe
9. 我不准你寫 basic CRUD raw sql 。你一切 db 操作都需要用 `php.utils_db` 完成
   validation basic CRUD RAW SQL queries，你必須在  `php.utils_db` 中新增對應的 unit
   test 與對應已有的 framework 來生成。不准自己生成。

The Claude code commented above
