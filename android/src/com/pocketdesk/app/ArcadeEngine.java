package com.pocketdesk.app;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;

import java.util.ArrayList;
import java.util.List;
import java.util.Random;

/**
 * Native 480x854 Self-Playing Retro Arcade AI Demo Engine (5 classic games).
 * Modes: 0=AutoCycle, 1=Tetris, 2=Snake, 3=Breakout, 4=GameOfLife, 5=Raiden
 */
public class ArcadeEngine {
    public static final String[] MODE_NAMES = {
            "自动切换", "俄罗斯方块", "贪吃蛇", "打砖块", "生命游戏", "雷电打飞机"
    };
    private static final int GAME_COUNT = 5;

    private static final int[] PIECE_COLORS = {
            0xFF00E5FF, 0xFFFFD60A, 0xFFBF5AF2, 0xFF30D158,
            0xFFFF453A, 0xFF0A84FF, 0xFFFF9F0A
    };
    private static final int[][][] PIECES = {
            {{0, 0}, {1, 0}, {2, 0}, {3, 0}},
            {{0, 0}, {1, 0}, {0, 1}, {1, 1}},
            {{1, 0}, {0, 1}, {1, 1}, {2, 1}},
            {{1, 0}, {2, 0}, {0, 1}, {1, 1}},
            {{0, 0}, {1, 0}, {1, 1}, {2, 1}},
            {{0, 0}, {0, 1}, {1, 1}, {2, 1}},
            {{2, 0}, {0, 1}, {1, 1}, {2, 1}}
    };

    private final Random rng = new Random();
    private final Paint pFill = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pStroke = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint pText = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF tmpR = new RectF();

    private int mode = 0; // 0=Auto, 1=Tetris, 2=Snake, 3=Breakout, 4=Life, 5=Raiden
    private int activeGame = 5; // Start on Raiden so user sees it right away!
    private long lastAutoSwitch = System.currentTimeMillis();
    private int tickCount = 0;

    // --- 1. Tetris State (10x20) ---
    private static final int T_COLS = 10, T_ROWS = 20;
    private final int[][] tBoard = new int[T_ROWS][T_COLS];
    private int tPid, tNextPid, tRot, tX, tY, tTargetRot, tTargetX, tScore, tLines;

    // --- 2. Snake State (16x22) ---
    private static final int S_COLS = 16, S_ROWS = 22;
    private final List<int[]> snake = new ArrayList<int[]>();
    private int foodX = 8, foodY = 8, sScore = 0;

    // --- 3. Breakout State ---
    private static final int B_ROWS = 6, B_COLS = 10;
    private final boolean[][] bricks = new boolean[B_ROWS][B_COLS];
    private float ballX = 0.5f, ballY = 0.65f, ballVx = 0.015f, ballVy = -0.018f;
    private float padX = 0.5f;
    private int bScore = 0, bLevel = 1;

    // --- 4. Game of Life (22x30) ---
    private static final int L_COLS = 22, L_ROWS = 30;
    private boolean[][] lifeA = new boolean[L_ROWS][L_COLS];
    private boolean[][] lifeB = new boolean[L_ROWS][L_COLS];
    private int lifeGen = 0, lifeStagnant = 0, lifeLastAlive = 0;

    // --- 5. Neon Raiden Vertical Shmup AI ---
    private static class RBullet {
        float x, y, vx, vy;
        boolean enemy;
        int col;
        RBullet(float x, float y, float vx, float vy, boolean enemy, int col) {
            this.x = x; this.y = y; this.vx = vx; this.vy = vy; this.enemy = enemy; this.col = col;
        }
    }
    private static class REnemy {
        float x, y, vx, vy, r;
        int hp, maxHp, col, shootCd;
        boolean boss;
        REnemy(float x, float y, float vx, float vy, float r, int hp, int col, boolean boss) {
            this.x = x; this.y = y; this.vx = vx; this.vy = vy;
            this.r = r; this.hp = hp; this.maxHp = hp; this.col = col; this.boss = boss;
            this.shootCd = 10 + (int) (Math.random() * 18);
        }
    }
    private static class RExpl {
        float x, y, r;
        int life, col;
        RExpl(float x, float y, int col, int life) {
            this.x = x; this.y = y; this.r = 4f; this.col = col; this.life = life;
        }
    }
    private final float[][] rStars = new float[36][3]; // x, y, speed
    private final List<RBullet> rBullets = new ArrayList<RBullet>();
    private final List<REnemy> rEnemies = new ArrayList<REnemy>();
    private final List<RExpl> rExpls = new ArrayList<RExpl>();
    private float rPlayerX = 0.5f, rPlayerY = 0.87f;
    private int rScore = 0, rKills = 0, rWave = 1, rSpawnCd = 0;

    public ArcadeEngine() {
        pFill.setStyle(Paint.Style.FILL);
        pStroke.setStyle(Paint.Style.STROKE);
        pText.setTypeface(Typeface.create(Typeface.MONOSPACE, Typeface.BOLD));
        resetTetris();
        resetSnake();
        resetBreakout();
        resetLife();
        resetRaiden();
    }

    public int getMode() {
        return mode;
    }

    public String getModeName() {
        return MODE_NAMES[mode];
    }

    public void setMode(int m) {
        mode = ((m % MODE_NAMES.length) + MODE_NAMES.length) % MODE_NAMES.length;
        if (mode >= 1 && mode <= GAME_COUNT) {
            activeGame = mode;
        }
        lastAutoSwitch = System.currentTimeMillis();
    }

    public void nextGameManual() {
        if (mode == 0) {
            activeGame = (activeGame % GAME_COUNT) + 1;
            lastAutoSwitch = System.currentTimeMillis();
        } else {
            setMode((mode % GAME_COUNT) + 1);
        }
    }

    public void step() {
        tickCount++;
        if (mode == 0 && System.currentTimeMillis() - lastAutoSwitch > 25000L) {
            activeGame = (activeGame % GAME_COUNT) + 1;
            lastAutoSwitch = System.currentTimeMillis();
        }
        switch (activeGame) {
            case 1:
                if (tickCount % 2 == 0) stepTetris();
                break;
            case 2:
                if (tickCount % 2 == 0) stepSnake();
                break;
            case 3:
                stepBreakout();
                break;
            case 4:
                if (tickCount % 3 == 0) stepLife();
                break;
            case 5:
                stepRaiden();
                break;
        }
    }

    public void draw(Canvas c, float x, float y, float w, float h) {
        tmpR.set(x, y, x + w, y + h);
        pFill.setColor(0xFF0A0E18);
        c.drawRoundRect(tmpR, 16, 16, pFill);
        pStroke.setColor(0xFF233352);
        pStroke.setStrokeWidth(2f);
        c.drawRoundRect(tmpR, 16, 16, pStroke);

        switch (activeGame) {
            case 1: drawTetris(c, x, y, w, h); break;
            case 2: drawSnake(c, x, y, w, h); break;
            case 3: drawBreakout(c, x, y, w, h); break;
            case 4: drawLife(c, x, y, w, h); break;
            case 5: drawRaiden(c, x, y, w, h); break;
        }
    }

    // ==================== 1. NEON TETRIS AI ====================
    private void resetTetris() {
        for (int r = 0; r < T_ROWS; r++)
            for (int col = 0; col < T_COLS; col++) tBoard[r][col] = 0;
        tScore = 0;
        tLines = 0;
        tNextPid = rng.nextInt(PIECES.length);
        spawnTetris();
    }

    private int[][] rotCells(int pid, int rot) {
        int[][] base = PIECES[pid];
        int[][] out = new int[4][2];
        for (int i = 0; i < 4; i++) {
            int cx = base[i][0], cy = base[i][1];
            for (int k = 0; k < (rot & 3); k++) {
                int nx = -cy, ny = cx;
                cx = nx;
                cy = ny;
            }
            out[i][0] = cx;
            out[i][1] = cy;
        }
        int minX = 99, minY = 99;
        for (int i = 0; i < 4; i++) {
            if (out[i][0] < minX) minX = out[i][0];
            if (out[i][1] < minY) minY = out[i][1];
        }
        for (int i = 0; i < 4; i++) {
            out[i][0] -= minX;
            out[i][1] -= minY;
        }
        return out;
    }

    private boolean validTetris(int pid, int px, int py, int rot) {
        int[][] cells = rotCells(pid, rot);
        for (int i = 0; i < 4; i++) {
            int x = px + cells[i][0], y = py + cells[i][1];
            if (x < 0 || x >= T_COLS || y >= T_ROWS) return false;
            if (y >= 0 && tBoard[y][x] != 0) return false;
        }
        return true;
    }

    private void spawnTetris() {
        tPid = tNextPid;
        tNextPid = rng.nextInt(PIECES.length);
        tRot = 0;
        tX = 3;
        tY = 0;
        if (!validTetris(tPid, tX, tY, tRot)) {
            resetTetris();
            return;
        }
        chooseBestTetrisMove();
    }

    private void chooseBestTetrisMove() {
        double best = -1e9;
        tTargetRot = 0;
        tTargetX = 3;
        for (int r = 0; r < 4; r++) {
            int[][] cells = rotCells(tPid, r);
            int maxW = 0;
            for (int i = 0; i < 4; i++) if (cells[i][0] > maxW) maxW = cells[i][0];
            for (int x = 0; x <= T_COLS - 1 - maxW; x++) {
                if (!validTetris(tPid, x, 0, r)) continue;
                int y = 0;
                while (validTetris(tPid, x, y + 1, r)) y++;
                int[][] sim = new int[T_ROWS][T_COLS];
                for (int rr = 0; rr < T_ROWS; rr++) System.arraycopy(tBoard[rr], 0, sim[rr], 0, T_COLS);
                for (int i = 0; i < 4; i++) {
                    int ny = y + cells[i][1], nx = x + cells[i][0];
                    if (ny >= 0 && ny < T_ROWS) sim[ny][nx] = 1;
                }
                int cleared = 0;
                for (int rr = 0; rr < T_ROWS; rr++) {
                    boolean full = true;
                    for (int cc = 0; cc < T_COLS; cc++) if (sim[rr][cc] == 0) { full = false; break; }
                    if (full) cleared++;
                }
                int holes = 0, sumH = 0, bump = 0;
                int[] hs = new int[T_COLS];
                for (int cc = 0; cc < T_COLS; cc++) {
                    boolean seen = false;
                    for (int rr = 0; rr < T_ROWS; rr++) {
                        if (sim[rr][cc] != 0) {
                            if (!seen) { hs[cc] = T_ROWS - rr; seen = true; }
                        } else if (seen) holes++;
                    }
                    sumH += hs[cc];
                    if (cc > 0) bump += Math.abs(hs[cc] - hs[cc - 1]);
                }
                double sc = cleared * 14.0 - sumH * 0.55 - holes * 5.2 - bump * 0.35;
                if (sc > best) {
                    best = sc;
                    tTargetRot = r;
                    tTargetX = x;
                }
            }
        }
    }

    private void stepTetris() {
        if (tRot != tTargetRot && validTetris(tPid, tX, tY, (tRot + 1) & 3)) {
            tRot = (tRot + 1) & 3;
            return;
        }
        if (tX < tTargetX && validTetris(tPid, tX + 1, tY, tRot)) {
            tX++;
            return;
        }
        if (tX > tTargetX && validTetris(tPid, tX - 1, tY, tRot)) {
            tX--;
            return;
        }
        if (validTetris(tPid, tX, tY + 1, tRot)) {
            tY++;
        } else {
            int[][] cells = rotCells(tPid, tRot);
            int col = PIECE_COLORS[tPid];
            for (int i = 0; i < 4; i++) {
                int ny = tY + cells[i][1], nx = tX + cells[i][0];
                if (ny >= 0 && ny < T_ROWS && nx >= 0 && nx < T_COLS) tBoard[ny][nx] = col;
            }
            int cleared = 0;
            for (int r = T_ROWS - 1; r >= 0; r--) {
                boolean full = true;
                for (int cc = 0; cc < T_COLS; cc++) if (tBoard[r][cc] == 0) { full = false; break; }
                if (full) {
                    cleared++;
                    for (int rr = r; rr > 0; rr--) System.arraycopy(tBoard[rr - 1], 0, tBoard[rr], 0, T_COLS);
                    for (int cc = 0; cc < T_COLS; cc++) tBoard[0][cc] = 0;
                    r++;
                }
            }
            if (cleared > 0) {
                tLines += cleared;
                tScore += cleared * cleared * 100;
            }
            spawnTetris();
        }
    }

    private void drawTetris(Canvas c, float x, float y, float w, float h) {
        drawHeader(c, x, y, w, "NEON TETRIS AI", "SCORE " + tScore + " · L" + tLines, 0xFF00E5FF);
        float cell = 29f;
        float bx = x + 22f;
        float by = y + 58f;
        float bw = T_COLS * cell;
        float bh = T_ROWS * cell;

        pFill.setColor(0xFF0E1422);
        c.drawRoundRect(bx - 4, by - 4, bx + bw + 4, by + bh + 4, 8, 8, pFill);
        pStroke.setColor(0xFF283A5C);
        pStroke.setStrokeWidth(2f);
        c.drawRoundRect(bx - 4, by - 4, bx + bw + 4, by + bh + 4, 8, 8, pStroke);

        for (int r = 0; r < T_ROWS; r++) {
            for (int col = 0; col < T_COLS; col++) {
                int v = tBoard[r][col];
                pFill.setColor(v != 0 ? v : 0xFF141C2E);
                c.drawRoundRect(bx + col * cell + 2, by + r * cell + 2,
                        bx + (col + 1) * cell - 2, by + (r + 1) * cell - 2, 4, 4, pFill);
            }
        }
        int[][] cells = rotCells(tPid, tRot);
        pFill.setColor(PIECE_COLORS[tPid]);
        for (int i = 0; i < 4; i++) {
            int cx = tX + cells[i][0], cy = tY + cells[i][1];
            if (cy >= 0) {
                c.drawRoundRect(bx + cx * cell + 2, by + cy * cell + 2,
                        bx + (cx + 1) * cell - 2, by + (cy + 1) * cell - 2, 4, 4, pFill);
            }
        }

        // Right side NEXT preview + Stats
        float rx = bx + bw + 18f;
        float rw = x + w - rx - 14f;
        pFill.setColor(0xFF101626);
        c.drawRoundRect(rx, by, rx + rw, by + 132, 12, 12, pFill);
        pStroke.setColor(0xFF283A5C);
        c.drawRoundRect(rx, by, rx + rw, by + 132, 12, 12, pStroke);
        drawSmallText(c, "NEXT", rx + rw / 2f, by + 26, 16, 0xFF8B9BB8, Paint.Align.CENTER);
        int[][] nc = rotCells(tNextPid, 0);
        pFill.setColor(PIECE_COLORS[tNextPid]);
        for (int i = 0; i < 4; i++) {
            float nx = rx + 20 + nc[i][0] * 20;
            float ny = by + 48 + nc[i][1] * 20;
            c.drawRoundRect(nx, ny, nx + 17, ny + 17, 3, 3, pFill);
        }

        pFill.setColor(0xFF101626);
        c.drawRoundRect(rx, by + 150, rx + rw, by + 280, 12, 12, pFill);
        drawSmallText(c, "SCORE", rx + rw / 2f, by + 182, 15, 0xFF8B9BB8, Paint.Align.CENTER);
        drawSmallText(c, String.valueOf(tScore), rx + rw / 2f, by + 214, 24, 0xFFFFD60A, Paint.Align.CENTER);
        drawSmallText(c, "LINES", rx + rw / 2f, by + 246, 14, 0xFF8B9BB8, Paint.Align.CENTER);
        drawSmallText(c, String.valueOf(tLines), rx + rw / 2f, by + 270, 20, 0xFF30D158, Paint.Align.CENTER);
    }

    // ==================== 2. NEON SNAKE AI ====================
    private void resetSnake() {
        snake.clear();
        snake.add(new int[]{8, 11});
        snake.add(new int[]{7, 11});
        snake.add(new int[]{6, 11});
        sScore = 0;
        spawnFood();
    }

    private void spawnFood() {
        for (int tries = 0; tries < 80; tries++) {
            int fx = rng.nextInt(S_COLS), fy = rng.nextInt(S_ROWS);
            if (!isSnakeAt(fx, fy)) {
                foodX = fx;
                foodY = fy;
                return;
            }
        }
    }

    private boolean isSnakeAt(int x, int y) {
        for (int[] s : snake) if (s[0] == x && s[1] == y) return true;
        return false;
    }

    private void stepSnake() {
        int[] head = snake.get(0);
        int[][] dirs = {{1, 0}, {-1, 0}, {0, 1}, {0, -1}};
        int bestX = -1, bestY = -1;
        int bestDist = 9999;
        for (int[] d : dirs) {
            int nx = head[0] + d[0], ny = head[1] + d[1];
            if (nx < 0 || nx >= S_COLS || ny < 0 || ny >= S_ROWS) continue;
            if (isSnakeAt(nx, ny)) continue;
            int dist = Math.abs(nx - foodX) + Math.abs(ny - foodY);
            // Count free neighbors to avoid dead-ends
            int freeN = 0;
            for (int[] d2 : dirs) {
                int ax = nx + d2[0], ay = ny + d2[1];
                if (ax >= 0 && ax < S_COLS && ay >= 0 && ay < S_ROWS && !isSnakeAt(ax, ay)) freeN++;
            }
            int score = dist * 4 - freeN * 2;
            if (score < bestDist) {
                bestDist = score;
                bestX = nx;
                bestY = ny;
            }
        }
        if (bestX < 0) {
            resetSnake();
            return;
        }
        snake.add(0, new int[]{bestX, bestY});
        if (bestX == foodX && bestY == foodY) {
            sScore += 10;
            if (snake.size() > 80) resetSnake();
            else spawnFood();
        } else {
            snake.remove(snake.size() - 1);
        }
    }

    private void drawSnake(Canvas c, float x, float y, float w, float h) {
        drawHeader(c, x, y, w, "NEON SNAKE AI", "LEN " + snake.size() + " · " + sScore, 0xFF30D158);
        float cell = 26f;
        float bx = x + (w - S_COLS * cell) / 2f;
        float by = y + 60f;
        pFill.setColor(0xFF0E1422);
        c.drawRoundRect(bx - 4, by - 4, bx + S_COLS * cell + 4, by + S_ROWS * cell + 4, 10, 10, pFill);

        // Food
        pFill.setColor(0xFFFF375F);
        c.drawCircle(bx + (foodX + 0.5f) * cell, by + (foodY + 0.5f) * cell, cell * 0.42f, pFill);

        // Snake segments
        int n = snake.size();
        for (int i = n - 1; i >= 0; i--) {
            int[] seg = snake.get(i);
            pFill.setColor(i == 0 ? 0xFF00E5FF : (i % 2 == 0 ? 0xFF30D158 : 0xFF22B84A));
            c.drawRoundRect(bx + seg[0] * cell + 2, by + seg[1] * cell + 2,
                    bx + (seg[0] + 1) * cell - 2, by + (seg[1] + 1) * cell - 2, 6, 6, pFill);
        }
    }

    // ==================== 3. NEON BREAKOUT AI ====================
    private void resetBreakout() {
        for (int r = 0; r < B_ROWS; r++)
            for (int col = 0; col < B_COLS; col++) bricks[r][col] = true;
        ballX = 0.5f;
        ballY = 0.68f;
        ballVx = (rng.nextBoolean() ? 1 : -1) * 0.016f;
        ballVy = -0.019f;
        padX = 0.5f;
    }

    private void stepBreakout() {
        ballX += ballVx;
        ballY += ballVy;
        if (ballX < 0.03f) { ballX = 0.03f; ballVx = Math.abs(ballVx); }
        if (ballX > 0.97f) { ballX = 0.97f; ballVx = -Math.abs(ballVx); }
        if (ballY < 0.03f) { ballY = 0.03f; ballVy = Math.abs(ballVy); }

        // Auto-tracking paddle
        float target = ballX + (float) Math.sin(tickCount * 0.05) * 0.04f;
        padX += Math.max(-0.045f, Math.min(0.045f, target - padX));
        padX = Math.max(0.12f, Math.min(0.88f, padX));

        // Paddle bounce
        if (ballY >= 0.89f && ballY <= 0.94f && Math.abs(ballX - padX) <= 0.14f && ballVy > 0) {
            ballVy = -Math.abs(ballVy);
            ballVx = (ballX - padX) * 0.18f;
            if (Math.abs(ballVx) < 0.008f) ballVx = ballVx >= 0 ? 0.01f : -0.01f;
        }
        if (ballY > 0.99f) {
            ballY = 0.65f;
            ballVy = -0.019f;
        }

        // Bricks collision (y in 0.08..0.38)
        int remain = 0;
        for (int r = 0; r < B_ROWS; r++) {
            float by0 = 0.08f + r * 0.052f, by1 = by0 + 0.042f;
            for (int col = 0; col < B_COLS; col++) {
                if (!bricks[r][col]) continue;
                remain++;
                float bx0 = 0.02f + col * 0.096f, bx1 = bx0 + 0.088f;
                if (ballX >= bx0 && ballX <= bx1 && ballY >= by0 && ballY <= by1) {
                    bricks[r][col] = false;
                    ballVy = -ballVy;
                    bScore += 20;
                    remain--;
                }
            }
        }
        if (remain == 0) {
            bLevel++;
            resetBreakout();
        }
    }

    private void drawBreakout(Canvas c, float x, float y, float w, float h) {
        drawHeader(c, x, y, w, "NEON BREAKOUT AI", "LV" + bLevel + " · " + bScore, 0xFFFF9F0A);
        float ax = x + 16f, ay = y + 58f, aw = w - 32f, ah = h - 74f;
        pFill.setColor(0xFF0E1422);
        c.drawRoundRect(ax, ay, ax + aw, ay + ah, 10, 10, pFill);

        int[] rowCols = {0xFFFF375F, 0xFFFF9F0A, 0xFFFFD60A, 0xFF30D158, 0xFF00E5FF, 0xFFBF5AF2};
        for (int r = 0; r < B_ROWS; r++) {
            pFill.setColor(rowCols[r % rowCols.length]);
            float by0 = ay + (0.08f + r * 0.052f) * ah;
            float bh = 0.040f * ah;
            for (int col = 0; col < B_COLS; col++) {
                if (!bricks[r][col]) continue;
                float bx0 = ax + (0.02f + col * 0.096f) * aw;
                c.drawRoundRect(bx0, by0, bx0 + 0.086f * aw, by0 + bh, 5, 5, pFill);
            }
        }
        // Paddle
        pFill.setColor(0xFF00E5FF);
        float pw = 0.24f * aw;
        float px = ax + padX * aw - pw / 2f;
        float py = ay + 0.90f * ah;
        c.drawRoundRect(px, py, px + pw, py + 14f, 7, 7, pFill);
        // Ball
        pFill.setColor(0xFFFFFFFF);
        c.drawCircle(ax + ballX * aw, ay + ballY * ah, 9f, pFill);
    }

    // ==================== 4. CONWAY'S GAME OF LIFE ====================
    private void resetLife() {
        lifeGen = 0;
        lifeStagnant = 0;
        for (int r = 0; r < L_ROWS; r++)
            for (int col = 0; col < L_COLS; col++)
                lifeA[r][col] = rng.nextFloat() < 0.28f;
    }

    private void stepLife() {
        int alive = 0;
        for (int r = 0; r < L_ROWS; r++) {
            for (int col = 0; col < L_COLS; col++) {
                int nb = 0;
                for (int dr = -1; dr <= 1; dr++) {
                    for (int dc = -1; dc <= 1; dc++) {
                        if (dr == 0 && dc == 0) continue;
                        int nr = (r + dr + L_ROWS) % L_ROWS;
                        int nc = (col + dc + L_COLS) % L_COLS;
                        if (lifeA[nr][nc]) nb++;
                    }
                }
                boolean next = lifeA[r][col] ? (nb == 2 || nb == 3) : (nb == 3);
                lifeB[r][col] = next;
                if (next) alive++;
            }
        }
        boolean[][] tmp = lifeA;
        lifeA = lifeB;
        lifeB = tmp;
        lifeGen++;
        if (Math.abs(alive - lifeLastAlive) <= 1) lifeStagnant++;
        else lifeStagnant = 0;
        lifeLastAlive = alive;
        if (alive < 12 || lifeStagnant > 20 || lifeGen > 240) resetLife();
    }

    private void drawLife(Canvas c, float x, float y, float w, float h) {
        drawHeader(c, x, y, w, "GAME OF LIFE", "GEN " + lifeGen + " · " + lifeLastAlive, 0xFFBF5AF2);
        float cell = 19f;
        float bx = x + (w - L_COLS * cell) / 2f;
        float by = y + 60f;
        pFill.setColor(0xFF0E1422);
        c.drawRoundRect(bx - 4, by - 4, bx + L_COLS * cell + 4, by + L_ROWS * cell + 4, 10, 10, pFill);

        for (int r = 0; r < L_ROWS; r++) {
            for (int col = 0; col < L_COLS; col++) {
                if (lifeA[r][col]) {
                    pFill.setColor(((r + col) % 2 == 0) ? 0xFF00E5FF : 0xFFBF5AF2);
                    c.drawRoundRect(bx + col * cell + 2, by + r * cell + 2,
                            bx + (col + 1) * cell - 2, by + (r + 1) * cell - 2, 4, 4, pFill);
                }
            }
        }
    }

    // ==================== 5. NEON RAIDEN SHMUP AI ====================
    private void resetRaiden() {
        rBullets.clear();
        rEnemies.clear();
        rExpls.clear();
        rPlayerX = 0.5f;
        rPlayerY = 0.87f;
        rScore = 0;
        rKills = 0;
        rWave = 1;
        rSpawnCd = 4;
        for (int i = 0; i < rStars.length; i++) {
            rStars[i][0] = rng.nextFloat();
            rStars[i][1] = rng.nextFloat();
            rStars[i][2] = 0.004f + rng.nextFloat() * 0.014f;
        }
    }

    private void stepRaiden() {
        // 1. Scroll parallax starfield
        for (int i = 0; i < rStars.length; i++) {
            rStars[i][1] += rStars[i][2];
            if (rStars[i][1] > 1.0f) {
                rStars[i][1] = 0.0f;
                rStars[i][0] = rng.nextFloat();
            }
        }

        // 2. Smart Dodging + Targeting AI
        float dodgeDx = 0f;
        boolean dodging = false;
        for (int i = 0; i < rBullets.size(); i++) {
            RBullet b = rBullets.get(i);
            if (!b.enemy) continue;
            float dy = rPlayerY - b.y;
            if (dy > -0.04f && dy < 0.28f) {
                float dx = b.x - rPlayerX;
                if (Math.abs(dx) < 0.11f) {
                    dodgeDx += (dx >= 0f ? -1f : 1f) * (0.12f - Math.abs(dx));
                    dodging = true;
                }
            }
        }
        if (dodging) {
            rPlayerX += Math.max(-0.042f, Math.min(0.042f, dodgeDx * 1.4f));
        } else {
            // Track closest/lowest enemy to gun down
            REnemy tgt = null;
            float bestY = -1f;
            for (int i = 0; i < rEnemies.size(); i++) {
                REnemy e = rEnemies.get(i);
                if (e.y > bestY && e.y < 0.78f) {
                    bestY = e.y;
                    tgt = e;
                }
            }
            float desiredX = (tgt != null) ? tgt.x : (0.5f + (float) Math.sin(tickCount * 0.04) * 0.25f);
            rPlayerX += Math.max(-0.032f, Math.min(0.032f, desiredX - rPlayerX));
        }
        rPlayerX = Math.max(0.08f, Math.min(0.92f, rPlayerX));

        // 3. Player autofire (twin lasers + spread plasma at Wave 2+)
        if (tickCount % 3 == 0) {
            rBullets.add(new RBullet(rPlayerX - 0.030f, rPlayerY - 0.04f, 0f, -0.042f, false, 0xFF00E5FF));
            rBullets.add(new RBullet(rPlayerX + 0.030f, rPlayerY - 0.04f, 0f, -0.042f, false, 0xFF00E5FF));
            if (rWave >= 2 && tickCount % 6 == 0) {
                rBullets.add(new RBullet(rPlayerX, rPlayerY - 0.045f, -0.011f, -0.038f, false, 0xFFBF5AF2));
                rBullets.add(new RBullet(rPlayerX, rPlayerY - 0.045f, 0.011f, -0.038f, false, 0xFFBF5AF2));
            }
        }

        // 4. Spawn enemies / boss
        boolean hasBoss = false;
        for (int i = 0; i < rEnemies.size(); i++) if (rEnemies.get(i).boss) hasBoss = true;
        if (!hasBoss) {
            rSpawnCd--;
            if (rSpawnCd <= 0 && rEnemies.size() < 7) {
                if (rKills > 0 && rKills % 12 == 0) {
                    rEnemies.add(new REnemy(0.5f, 0.08f, 0.010f, 0.003f, 0.085f, 26 + rWave * 6, 0xFFFF375F, true));
                    rSpawnCd = 40;
                } else {
                    int[] cols = {0xFFFF453A, 0xFFFF9F0A, 0xFFBF5AF2, 0xFFFFD60A};
                    float ex = 0.12f + rng.nextFloat() * 0.76f;
                    float evx = (rng.nextFloat() - 0.5f) * 0.014f;
                    rEnemies.add(new REnemy(ex, 0.02f, evx, 0.008f + rng.nextFloat() * 0.006f,
                            0.042f, 3 + (rWave / 2), cols[rng.nextInt(cols.length)], false));
                    rSpawnCd = Math.max(9, 18 - rWave);
                }
            }
        }

        // 5. Update enemies & enemy firing
        for (int i = rEnemies.size() - 1; i >= 0; i--) {
            REnemy e = rEnemies.get(i);
            e.x += e.vx;
            if (e.boss) {
                if (e.y < 0.17f) e.y += e.vy;
                if (e.x < 0.16f || e.x > 0.84f) e.vx = -e.vx;
            } else {
                e.y += e.vy;
                if (e.x < 0.08f || e.x > 0.92f) e.vx = -e.vx;
            }
            e.shootCd--;
            if (e.shootCd <= 0 && e.y < 0.65f) {
                if (e.boss) {
                    for (int k = -1; k <= 1; k++) {
                        rBullets.add(new RBullet(e.x, e.y + 0.05f, k * 0.009f, 0.017f, true, 0xFFFFD60A));
                    }
                    e.shootCd = 18;
                } else {
                    float dx = rPlayerX - e.x, dy = rPlayerY - e.y;
                    float dist = (float) Math.max(0.05, Math.sqrt(dx * dx + dy * dy));
                    rBullets.add(new RBullet(e.x, e.y + 0.03f, (dx / dist) * 0.014f, (dy / dist) * 0.017f, true, 0xFFFF453A));
                    e.shootCd = 28 + rng.nextInt(20);
                }
            }
            if (e.y > 1.05f) rEnemies.remove(i);
        }

        // 6. Update bullets & collisions
        for (int i = rBullets.size() - 1; i >= 0; i--) {
            RBullet b = rBullets.get(i);
            b.x += b.vx;
            b.y += b.vy;
            if (b.x < -0.05f || b.x > 1.05f || b.y < -0.05f || b.y > 1.05f) {
                rBullets.remove(i);
                continue;
            }
            if (!b.enemy) {
                boolean hit = false;
                for (int j = rEnemies.size() - 1; j >= 0; j--) {
                    REnemy e = rEnemies.get(j);
                    if (Math.abs(b.x - e.x) < e.r && Math.abs(b.y - e.y) < e.r * 0.85f) {
                        e.hp--;
                        hit = true;
                        if (e.hp <= 0) {
                            rExpls.add(new RExpl(e.x, e.y, e.col, e.boss ? 16 : 9));
                            rScore += e.boss ? 500 : 50;
                            rKills++;
                            if (e.boss) rWave++;
                            rEnemies.remove(j);
                        }
                        break;
                    }
                }
                if (hit) rBullets.remove(i);
            }
        }

        // 7. Update explosions
        for (int i = rExpls.size() - 1; i >= 0; i--) {
            RExpl ex = rExpls.get(i);
            ex.r += 3.6f;
            ex.life--;
            if (ex.life <= 0) rExpls.remove(i);
        }
    }

    private void drawRaiden(Canvas c, float x, float y, float w, float h) {
        drawHeader(c, x, y, w, "NEON RAIDEN AI", "W" + rWave + " · " + rScore, 0xFF00E5FF);
        float ax = x + 14f, ay = y + 54f, aw = w - 28f, ah = h - 68f;
        pFill.setColor(0xFF070B14);
        c.drawRoundRect(ax, ay, ax + aw, ay + ah, 10, 10, pFill);

        // Starfield
        for (int i = 0; i < rStars.length; i++) {
            float sx = ax + rStars[i][0] * aw;
            float sy = ay + rStars[i][1] * ah;
            boolean bright = rStars[i][2] > 0.012f;
            pFill.setColor(bright ? 0xFFB8E8FF : 0xFF324566);
            c.drawCircle(sx, sy, bright ? 2.2f : 1.4f, pFill);
        }

        // Enemies
        for (int i = 0; i < rEnemies.size(); i++) {
            REnemy e = rEnemies.get(i);
            float ex = ax + e.x * aw, ey = ay + e.y * ah;
            if (e.boss) {
                float bw = e.r * aw * 1.9f, bh = 34f;
                pFill.setColor(0xFF3A1228);
                c.drawRoundRect(ex - bw / 2f, ey - bh / 2f, ex + bw / 2f, ey + bh / 2f, 8, 8, pFill);
                pStroke.setColor(e.col);
                pStroke.setStrokeWidth(3f);
                c.drawRoundRect(ex - bw / 2f, ey - bh / 2f, ex + bw / 2f, ey + bh / 2f, 8, 8, pStroke);
                pFill.setColor(0xFFFFD60A);
                c.drawCircle(ex, ey, 9f, pFill);
                // Boss HP Bar
                float hpW = bw * Math.max(0f, e.hp / (float) e.maxHp);
                pFill.setColor(0xFF221426);
                c.drawRect(ex - bw / 2f, ey - bh / 2f - 10f, ex + bw / 2f, ey - bh / 2f - 4f, pFill);
                pFill.setColor(0xFFFF375F);
                c.drawRect(ex - bw / 2f, ey - bh / 2f - 10f, ex - bw / 2f + hpW, ey - bh / 2f - 4f, pFill);
            } else {
                // Enemy downward fighter
                pFill.setColor(e.col);
                c.drawRoundRect(ex - 16f, ey - 8f, ex + 16f, ey + 6f, 4, 4, pFill);
                c.drawCircle(ex, ey + 8f, 7f, pFill);
                pFill.setColor(0xFFFFFFFF);
                c.drawCircle(ex, ey, 3.5f, pFill);
            }
        }

        // Bullets
        for (int i = 0; i < rBullets.size(); i++) {
            RBullet b = rBullets.get(i);
            float bx = ax + b.x * aw, by = ay + b.y * ah;
            pFill.setColor(b.col);
            if (b.enemy) {
                c.drawCircle(bx, by, 5.5f, pFill);
                pFill.setColor(0xFFFFFFFF);
                c.drawCircle(bx, by, 2.2f, pFill);
            } else {
                c.drawRoundRect(bx - 2.5f, by - 11f, bx + 2.5f, by + 7f, 2, 2, pFill);
            }
        }

        // Explosions
        for (int i = 0; i < rExpls.size(); i++) {
            RExpl ex = rExpls.get(i);
            float cx = ax + ex.x * aw, cy = ay + ex.y * ah;
            pStroke.setColor(ex.col);
            pStroke.setStrokeWidth(3f);
            c.drawCircle(cx, cy, ex.r, pStroke);
            pFill.setColor(0xFFFFD60A);
            c.drawCircle(cx, cy, Math.max(2f, ex.r * 0.35f), pFill);
        }

        // Player Raiden Fighter Jet
        float px = ax + rPlayerX * aw, py = ay + rPlayerY * ah;
        // Twin afterburners
        float flame = (tickCount % 2 == 0) ? 14f : 9f;
        pFill.setColor(0xFFFF9F0A);
        c.drawCircle(px - 7f, py + 16f + flame * 0.3f, 4.5f, pFill);
        c.drawCircle(px + 7f, py + 16f + flame * 0.3f, 4.5f, pFill);
        // Wings
        pFill.setColor(0xFF0A84FF);
        c.drawRoundRect(px - 22f, py + 2f, px + 22f, py + 13f, 5, 5, pFill);
        // Fuselage
        pFill.setColor(0xFF00E5FF);
        c.drawRoundRect(px - 7f, py - 18f, px + 7f, py + 16f, 6, 6, pFill);
        // Cockpit
        pFill.setColor(0xFFFFFFFF);
        c.drawRoundRect(px - 3.5f, py - 8f, px + 3.5f, py + 3f, 3, 3, pFill);
    }

    private void drawHeader(Canvas c, float x, float y, float w, String title, String right, int col) {
        drawSmallText(c, title, x + 18, y + 36, 19, col, Paint.Align.LEFT);
        drawSmallText(c, right, x + w - 18, y + 36, 17, 0xFFE2E8F5, Paint.Align.RIGHT);
    }

    private void drawSmallText(Canvas c, String s, float x, float y, float sz, int col, Paint.Align align) {
        pText.setColor(col);
        pText.setTextSize(sz);
        pText.setTextAlign(align);
        c.drawText(s, x, y, pText);
    }
}
