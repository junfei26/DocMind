package store

import "testing"

// migrationVersion 必须把非法文件名报成错误而不是 panic（AGENTS.md §8.4-20）。
func TestMigrationVersion(t *testing.T) {
	cases := []struct {
		name string
		want int
		ok   bool
	}{
		{"0001_init.sql", 1, true},
		{"0012_add_roots_index.sql", 12, true},
		{"bad.sql", 0, false},
		{"0000_zero.sql", 0, false},
		{"-1_negative.sql", 0, false},
	}

	for _, c := range cases {
		got, err := migrationVersion(c.name)
		if c.ok {
			if err != nil {
				t.Fatalf("%q: 不该报错，得到 %v", c.name, err)
			}
			if got != c.want {
				t.Fatalf("%q: 版本 = %d，期望 %d", c.name, got, c.want)
			}
			continue
		}
		if err == nil {
			t.Fatalf("%q: 非法文件名必须报错", c.name)
		}
	}
}

// 迁移清单必须按版本号升序，否则新库会先应用高版本再应用低版本。
func TestMigrationNamesSorted(t *testing.T) {
	names, err := migrationNames()
	if err != nil {
		t.Fatalf("读取迁移目录: %v", err)
	}
	if len(names) == 0 {
		t.Fatal("嵌入式迁移目录为空")
	}
	last := 0
	for _, name := range names {
		v, err := migrationVersion(name)
		if err != nil {
			t.Fatalf("%s: %v", name, err)
		}
		if v <= last {
			t.Fatalf("迁移未按版本升序：%s（版本 %d，上一个 %d）", name, v, last)
		}
		last = v
	}
}
