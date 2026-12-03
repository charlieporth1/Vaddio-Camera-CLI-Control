#!/bin/bash
export SCRIPT_DIR=`realpath $0`
export SCRIPT_DIR=`dirname $SCRIPT_DIR`
cd $SCRIPT_DIR
./vaddio_control.py right --degrees 180
