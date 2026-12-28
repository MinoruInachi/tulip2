# Host tests for C code that needs AMY but not MicroPython.
#   make -C tests AMY=/path/to/amy
# AMY must be a checkout with the host hooks (amy_external_block_start_hook),
# already built there with `make`.
AMY ?= ../amy
AMY_OBJS = $(filter-out $(AMY)/src/amy-example.o $(AMY)/src/amy-message.o $(AMY)/src/amy-piano.o,$(wildcard $(AMY)/src/*.o))
CFLAGS = -O2 -DAMY_WAVETABLE -Wall -Wextra -Wno-unused-parameter -DMACOS -I$(AMY)/src -I../drivers
UNAME := $(shell uname)
ifeq ($(UNAME),Darwin)
AMY_OBJS += $(AMY)/src/macos_midi.m
LIBS = -framework AudioUnit -framework CoreAudio -framework CoreFoundation -framework CoreMIDI -framework Cocoa -lpthread -lm
else
LIBS = -lpthread -lm -ldl
endif

test: test_bus_seq
	./test_bus_seq

test_bus_seq: test_bus_seq.c ../drivers/bus_seq.c ../drivers/bus_seq.h
	$(CC) $(CFLAGS) -o $@ test_bus_seq.c ../drivers/bus_seq.c $(AMY_OBJS) $(LIBS)

clean:
	rm -f test_bus_seq
