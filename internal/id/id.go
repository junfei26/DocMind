// Package id 生成 UUIDv7（时间有序、可排序）。避免为这一个函数引入第三方依赖。
package id

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"sync/atomic"
	"time"
)

var fallbackCounter atomic.Uint64

// New 返回一个小写带连字符的 UUIDv7 字符串。
func New() string {
	var b [16]byte
	ms := uint64(time.Now().UnixMilli())
	b[0] = byte(ms >> 40)
	b[1] = byte(ms >> 32)
	b[2] = byte(ms >> 24)
	b[3] = byte(ms >> 16)
	b[4] = byte(ms >> 8)
	b[5] = byte(ms)

	if _, err := rand.Read(b[6:]); err != nil {
		// 熵源异常时退化为计数器，仍保证唯一与单调，不 panic。
		n := fallbackCounter.Add(1)
		for i := 0; i < 10; i++ {
			b[6+i] = byte(n >> (8 * (9 - i)))
		}
	}

	b[6] = (b[6] & 0x0f) | 0x70 // version 7
	b[8] = (b[8] & 0x3f) | 0x80 // variant RFC 4122

	var out [36]byte
	hex.Encode(out[0:8], b[0:4])
	out[8] = '-'
	hex.Encode(out[9:13], b[4:6])
	out[13] = '-'
	hex.Encode(out[14:18], b[6:8])
	out[18] = '-'
	hex.Encode(out[19:23], b[8:10])
	out[23] = '-'
	hex.Encode(out[24:36], b[10:16])
	return string(out[:])
}

// Random 返回 n 字节随机数的 base64url 编码（用于 sidecar token）。
func Random(n int) string {
	buf := make([]byte, n)
	if _, err := rand.Read(buf); err != nil {
		return fmt.Sprintf("fallback-%d", time.Now().UnixNano())
	}
	return base64url(buf)
}

func base64url(b []byte) string {
	const table = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
	var out []byte
	for i := 0; i < len(b); i += 3 {
		var chunk [3]byte
		n := copy(chunk[:], b[i:])
		out = append(out, table[chunk[0]>>2])
		out = append(out, table[((chunk[0]&0x03)<<4)|(chunk[1]>>4)])
		if n > 1 {
			out = append(out, table[((chunk[1]&0x0f)<<2)|(chunk[2]>>6)])
		}
		if n > 2 {
			out = append(out, table[chunk[2]&0x3f])
		}
	}
	return string(out)
}
